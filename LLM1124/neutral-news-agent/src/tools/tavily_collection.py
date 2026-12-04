"""Metadata-only Tavily experiment; source text never leaves response processing."""
from datetime import datetime
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
import time
from xml.sax.saxutils import escape

import pandas as pd
from dotenv import load_dotenv

from schemas.article import EventConfig
from tools.article_evidence_v2 import EvidenceStore
from tools.news_search import canonical_url, classify_content, domain_allowed, utc_now
from tools.tavily_search import TavilyRestClient, TavilyBudget, safe_save, search_once, sanitized
from tools.tavily_extract import plan_extract, extract_once


def explicit_date(value):
    if not isinstance(value, str):
        return None
    try:
        if re.match(r'^\d{4}-\d{2}-\d{2}(?:$|[T ])', value):
            return datetime.fromisoformat(value.replace('Z', '+00:00')).date().isoformat()
        return parsedate_to_datetime(value).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def text_metrics(text):
    text = text if isinstance(text, str) else ''
    words = re.findall(r"\b[\w]+(?:['’-][\w]+)*\b", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sentences = re.findall(r'[^.!?\n]{30,}[.!?](?:\s|$)', text)
    noise = sum(bool(re.search(r'cookie|subscribe|sign in|log in|privacy policy|all rights reserved|menu|advertisement', line, re.I)) for line in lines)
    blocked = bool(re.search(r'access denied|verify you are human|enable javascript to continue|subscribe to (?:continue|read)|login required', text, re.I))
    narrative = sum(len(re.findall(r'\b\w+\b', s)) for s in sentences)
    ratio = min(1.0, narrative / max(1, len(words)))
    # Completeness proxy, not a claim of full-article coverage or human quality review.
    good = len(words) >= 30 and len(sentences) >= 2 and ratio >= .35 and not blocked and noise / max(1, len(lines)) < .6
    return {'exists': bool(text.strip()), 'characters': len(text), 'words': len(words),
            'sha256': hashlib.sha256(text.encode()).hexdigest() if text else None,
            'sentence_count': len(sentences), 'narrative_word_ratio': round(ratio, 3),
            'noise_line_count': noise, 'paywall_or_challenge': blocked,
            'quality_pass': good, 'short_complete_candidate': good and len(words) < 100,
            'quality_basis': 'heuristic_sentence_structure_noise_access_checks_not_full_article_verification'}


def apply_readiness(c):
    c['technical_ready'] = all(c.get(k) for k in ('domain_match', 'date_verified', 'date_in_range', 'relevance_verified', 'text_quality_pass')) and c.get('article_type') == 'news' and not c.get('duplicate_of')
    c['analysis_ready'] = c['technical_ready'] and c.get('processing_permission') == 'allowed'
    c['external_analysis_ready'] = c['analysis_ready'] and c.get('external_api_permission') == 'allowed'
    return c


def validate_metadata(c, event):
    """Reject related-link keyword contamination without rereading or storing bodies."""
    headline = (c.get('title') or '').lower()
    topical_headline = any(term.lower() in headline for group in event.relevance_groups[:2] for term in group)
    c['response_keyword_groups_matched'] = c.get('response_keyword_groups_matched', c.get('relevance_verified', False))
    c['relevance_verified'] = c['response_keyword_groups_matched'] and topical_headline
    c['relevance_basis'] = 'response_keyword_groups_plus_topical_headline_heuristic_not_human_verification'
    url = c.get('url', '')
    if '/newsletters/' in url:
        c['article_type'] = 'newsletter'
    elif headline.startswith('full text of'):
        c['article_type'] = 'primary_document'
    elif headline.startswith('how ') and c.get('article_type') == 'news':
        c['article_type'] = 'feature_or_explainer'
    return apply_readiness(c)


class TavilyCollection:
    def __init__(self, root, client=None):
        import os
        self.root = Path(root)
        load_dotenv(self.root / '.env', override=False)
        self.started = time.perf_counter()
        self.started_at = utc_now()
        self.event = EventConfig.model_validate_json((self.root / 'configs/collection_event.json').read_text())
        sources = json.loads((self.root / 'configs/media_sources.json').read_text())
        if isinstance(sources, dict):
            sources = sources.get('sources', sources.get('media_sources', []))
        self.media = [m for m in sources if m.get('enabled') and m['role'] == 'perspective_analysis']
        self.by_id = {m['media_id']: m for m in self.media}
        self.base = self.root / 'data/raw/middle_east' / self.event.event_id
        self.out = self.base / 'tavily_test'
        self.out.mkdir(parents=True, exist_ok=True)
        self.previous = json.loads((self.base / 'article_candidates.json').read_text())
        self.old_log = json.loads((self.root / 'outputs/logs/news_collection_gaza_ceasefire_202501.json').read_text())
        self.store = EvidenceStore()
        self.store.add_previous(self.previous)
        p = self.root / 'outputs/logs/article_analysis_v2_gaza_ceasefire_202501_metadata.json'
        if p.exists():
            self.store.snapshots.extend(json.loads(p.read_text()))
        self.policy = json.loads((self.root / 'configs/collection_policy.json').read_text())
        self.blocked = [c['url'] for c in self.previous if c.get('http_status') in (401, 403) or c.get('extraction_status') == 'robots_disallowed_or_unverified' or any(r.get('allowed') is False for r in c.get('robots', []))]
        self.client = client or TavilyRestClient(os.environ.get('TAVILY_API_KEY'))
        self.budget = TavilyBudget(self.out / 'request_ledger.json')
        self.preflight = None
        self.excluded = []

    def precheck(self):
        latest_usage = self.client.usage()
        guard = self.budget.free_guard(latest_usage)
        if not guard['allowed']:
            raise RuntimeError('Free quota not confirmed; no paid calls authorized.')
        quota_path = self.out / 'quota_preflight.json'
        self.preflight = json.loads(quota_path.read_text()) if quota_path.exists() else latest_usage
        if not quota_path.exists():
            safe_save(quota_path, self.preflight | {'guard': guard})
        return {'key_present': True, 'media_count': len(self.media), 'event': self.event.event_name,
                'free_quota_guard': guard, 'previous_candidates': len(self.previous),
                'previous_failure_counts': dict(pd.Series([c['extraction_status'] for c in self.previous]).value_counts().items())}

    def candidate(self, row, media):
        url = row.get('url') or ''
        raw, snippet = row.get('raw_content') or '', row.get('content') or ''
        title = row.get('title') or None
        metrics, content_metrics = text_metrics(raw), text_metrics(snippet)
        pub = self.store.publication(url, media)
        provider_day = explicit_date(row.get('published_date'))
        publisher_day = explicit_date(pub.get('published_at'))
        conflict = bool(publisher_day and provider_day and publisher_day != provider_day)
        published = pub.get('published_at') if not conflict else None
        verified = bool(published)
        actual_day = publisher_day if verified else None
        combined = ' '.join([title or '', snippet, raw]).lower()
        relevance = all(any(term.lower() in combined for term in group) for group in self.event.relevance_groups)
        kind = classify_content(url, title or '')
        if kind == 'unknown' and title and domain_allowed(url, media['domain']):
            kind = 'news'  # provisional metadata classification; no framing inference
        policy = self.policy['sources'].get(media['media_id'], {})
        agency = [name for name in ('Reuters', 'Associated Press', 'Agence France-Presse', 'AFP') if re.search(r'\b' + re.escape(name) + r'\b', raw[:2500])]
        c = {'article_id': hashlib.sha256((self.event.event_id + media['media_id'] + str(canonical_url(url))).encode()).hexdigest()[:24],
             'event_id': self.event.event_id, 'media_id': media['media_id'], 'media_name': media['name'], 'country': media['country'],
             'title': title, 'url': url, 'original_url': url, 'normalized_url': canonical_url(url), 'retrieved_at': utc_now(),
             'domain_match': domain_allowed(url, media['domain']), 'published_at': published,
             'provider_published_date': row.get('published_date'), 'provider_date_in_range': bool(provider_day and str(self.event.start_date) <= provider_day <= str(self.event.end_date)),
             'date_verified': verified, 'date_in_range': bool(actual_day and str(self.event.start_date) <= actual_day <= str(self.event.end_date)),
             'date_evidence': pub, 'date_conflict': conflict, 'modified_at': pub.get('modified_at'),
             'relevance_verified': relevance, 'relevance_basis': 'event_keyword_groups_in_returned_text_not_fact_verification',
             'article_type': kind, 'article_type_basis': 'url_title_provisional_not_editorial_review', 'score': row.get('score'),
             'search_success': True, 'content_exists': content_metrics['exists'], 'content_characters': content_metrics['characters'],
             'raw_content_exists': metrics['exists'], 'raw_content_characters': metrics['characters'],
             'word_count': metrics['words'], 'text_sha256': metrics['sha256'], 'quality_checks': metrics,
             'extraction_success': metrics['exists'], 'text_quality_pass': metrics['quality_pass'],
             'paywall_or_challenge': metrics['paywall_or_challenge'], 'duplicate_of': None,
             'syndication_agencies_mentioned': agency, 'syndication_status': 'agency_mention_not_proven_reprint' if agency else 'unverified',
             'processing_permission': 'unknown', 'storage_permission': 'unknown', 'external_api_permission': 'unknown',
             'permission_evidence_url': policy.get('terms_url') or policy.get('homepage'),
             'permission_reason': policy.get('review_note'), 'body_stored': False, 'body_sent_to_external_llm': False}
        return validate_metadata(c, self.event)

    def search(self, media):
        if self.preflight is None:
            raise RuntimeError('Run free quota precheck first')
        def consume(response):
            rows, seen = [], set()
            for result in response.get('results', [])[:3]:
                c = self.candidate(result, media)
                if any(self.store.identity(c['url'], u, media['domain'])['same_article'] for u in seen):
                    c['duplicate_of'] = next(iter(seen)) if len(seen) == 1 else 'earlier_same_article'
                    apply_readiness(c)
                seen.add(c['url'])
                rows.append(c)
            return {'query': response.get('query'), 'candidates': rows, 'result_count': len(rows)}
        rec = search_once(self.client, self.budget, self.event, media, consume)
        meta = rec.get('response_metadata') or {}
        return {'media_name': media['name'], 'status': rec['status'], 'http_status': meta.get('http_status'),
                'api_connection_success': meta.get('success', False), 'search_success': meta.get('result_count', 0) > 0,
                'candidate_count': meta.get('result_count', 0), 'usage': meta.get('usage'), 'elapsed_seconds': meta.get('elapsed_seconds')}

    def ledger(self):
        return json.loads(self.budget.path.read_text())['requests'] if self.budget.path.exists() else []

    def candidates(self):
        rows = [dict(c) for r in self.ledger() if r['kind'] == 'search' for c in (r.get('response_metadata') or {}).get('candidates', [])]
        for r in self.ledger():
            if r['kind'] == 'extract':
                for update in (r.get('response_metadata') or {}).get('updates', []):
                    for c in rows:
                        if canonical_url(c['url']) == canonical_url(update['url']):
                            c.update(update)
                            apply_readiness(c)
        return [validate_metadata(c, self.event) for c in rows]

    def extract(self):
        candidates = self.candidates()
        urls, self.excluded = plan_extract(candidates, self.blocked, self.store, self.by_id)
        safe_save(self.out / 'extract_plan.json', {'urls': urls, 'excluded': self.excluded})
        if not urls:
            return {'status': 'skipped', 'reason': 'no_eligible_insufficient_text_urls', 'excluded_count': len(self.excluded)}
        def consume(response):
            updates = []
            for result in response.get('results', []):
                url = result.get('url', '')
                if canonical_url(url) not in {canonical_url(u) for u in urls}:
                    continue
                m = text_metrics(result.get('raw_content'))
                updates.append({'url': url, 'raw_content_exists': m['exists'], 'raw_content_characters': m['characters'],
                                'word_count': m['words'], 'text_sha256': m['sha256'], 'quality_checks': m,
                                'extraction_success': m['exists'], 'text_quality_pass': m['quality_pass'],
                                'paywall_or_challenge': m['paywall_or_challenge'], 'extraction_method': 'tavily_extract'})
            return {'updates': updates, 'failed_urls': [r.get('url') for r in response.get('failed_results', [])],
                    'failure_reason': 'provider_failure_details_omitted_to_avoid_response_text_retention'}
        result = extract_once(self.client, self.budget, urls, consume)
        return {'status': result['status'], 'url_count': len(urls), 'metadata': result.get('response_metadata')}

    def comparison(self):
        rows = []
        for m in self.media:
            old = [c for c in self.previous if c['media_id'] == m['media_id']]
            new = [c for c in self.candidates() if c['media_id'] == m['media_id'] and not c['duplicate_of']]
            for method, items in [('OpenAI', old), ('Tavily', new)]:
                is_new = method == 'Tavily'
                record = next((r for r in self.ledger() if r['kind'] == 'search' and r['identity'] == m['media_id']), {})
                rows.append({'method': method, 'media_name': m['name'], 'country': m['country'],
                    'search_success': (record.get('response_metadata') or {}).get('result_count', 0) > 0 if is_new else bool(old),
                    'candidate_count': len(items), 'date_verified_count': sum(c.get('date_verified', False) if is_new else c.get('date_status') == 'in_range' for c in items),
                    'period_appropriate_count': sum(c.get('date_in_range', False) if is_new else c.get('date_status') == 'in_range' for c in items),
                    'extraction_success_count': sum(c.get('extraction_success', False) if is_new else c.get('extraction_succeeded', False) for c in items),
                    'text_quality_pass_count': sum(c['text_quality_pass'] for c in items) if is_new else None,
                    'technical_ready_count': sum(c['technical_ready'] for c in items) if is_new else None,
                    'analysis_ready_count': sum(c['analysis_ready'] for c in items) if is_new else 0,
                    'api_search_requests': 1, 'search_seconds': (record.get('response_metadata') or {}).get('elapsed_seconds') if is_new else None,
                    'usage_unit': 'credits' if is_new else 'tokens',
                    'quality_comparability_note': 'Old body text was not retained; old quality cannot be re-evaluated' })
        return pd.DataFrame(rows)

    def save(self):
        records, candidates = self.ledger(), self.candidates()
        search = [r for r in records if r['kind'] == 'search']
        extract = [r for r in records if r['kind'] == 'extract']
        errors = [{'kind': r['kind'], 'identity': r['identity'], 'status': r['status'], 'error_type': (r.get('response_metadata') or {}).get('error_type')} for r in records if r['status'] != 'completed']
        errors.extend({'kind': 'search', 'media_id': r['identity'], 'reason': 'empty_search_results', 'http_status': 200} for r in search if (r.get('response_metadata') or {}).get('success') and not (r.get('response_metadata') or {}).get('result_count'))
        for c in candidates:
            problems = [key for key in ('domain_match', 'date_verified', 'date_in_range', 'relevance_verified', 'text_quality_pass') if not c[key]]
            if problems:
                errors.append({'url': c['url'], 'validation_failures': problems})
        permission = [{'media_id': m['media_id'], 'processing_permission': 'unknown', 'storage_permission': 'unknown',
                       'external_api_permission': 'unknown', 'publisher_review': self.policy['sources'][m['media_id']],
                       'tavily_terms': 'https://www.tavily.com/terms',
                       'reason': 'API return does not confer publisher permission; no full text stored or sent to LLM'} for m in self.media]
        for filename, value in [('search_metadata.json', search), ('extraction_metadata.json', {'requests': extract, 'excluded': self.excluded}),
                                ('article_candidates.json', candidates), ('collection_errors.json', errors), ('collection_permission_review.json', permission)]:
            safe_save(self.out / filename, value)
        df = pd.DataFrame(sanitized(candidates)) if candidates else pd.DataFrame(columns=['media_name', 'title', 'url', 'published_at', 'word_count', 'text_quality_pass', 'analysis_ready'])
        df.drop(columns=['date_evidence', 'quality_checks'], errors='ignore').to_csv(self.out / 'article_quality_summary.csv', index=False)
        comparison = self.comparison()
        evaluation = self.root / 'outputs/evaluation'
        evaluation.mkdir(parents=True, exist_ok=True)
        comparison.to_csv(evaluation / 'news_collection_openai_vs_tavily.csv', index=False)
        post = self.client.usage()
        before = (self.preflight or {}).get('account', {}).get('plan_usage')
        after = post.get('account', {}).get('plan_usage')
        n = len(candidates)
        technical = [c for c in candidates if c['technical_ready']]
        text_valid = [c for c in candidates if c['domain_match'] and c['relevance_verified'] and c['text_quality_pass'] and c['article_type'] == 'news' and not c['duplicate_of']]
        summary = {'started_at': self.started_at, 'finished_at': utc_now(), 'elapsed_seconds': round(time.perf_counter() - self.started, 3),
            'search_requests': len(search), 'extract_requests': len(extract), 'extract_urls': sum(len(r['parameters']['urls']) for r in extract),
            'automatic_retries': 0, 'openai_requests': 0, 'candidate_count': n,
            'api_connection_success_media': sum(bool((r.get('response_metadata') or {}).get('success')) for r in search),
            'search_success_media': sum((r.get('response_metadata') or {}).get('result_count', 0) > 0 for r in search),
            'extraction_success_count': sum(c['extraction_success'] for c in candidates),
            'quality_pass_count': sum(c['text_quality_pass'] for c in candidates), 'date_verified_count': sum(c['date_verified'] for c in candidates),
            'technical_ready_count': len(technical), 'technical_ready_countries': sorted({c['country'] for c in technical}),
            'text_quality_countries_date_not_required': sorted({c['country'] for c in text_valid}),
            'analysis_ready_count': sum(c['analysis_ready'] for c in candidates), 'analysis_ready_countries': sorted({c['country'] for c in candidates if c['analysis_ready']}),
            'raw_extraction_rate_candidates': sum(c['extraction_success'] for c in candidates) / max(1, n),
            'strict_technical_rate_candidates': len(technical) / max(1, n),
            'analysis_ready_rate_candidates': sum(c['analysis_ready'] for c in candidates) / max(1, n),
            'preflight': self.preflight, 'postflight': post, 'credit_delta': after - before if isinstance(after, (float, int)) and isinstance(before, (float, int)) else None,
            'api_elapsed_seconds': round(sum((r.get('response_metadata') or {}).get('elapsed_seconds', 0) for r in records), 3),
            'response_reported_credits': sum(((r.get('response_metadata') or {}).get('usage') or {}).get('credits', 0) for r in records),
            'usage_counter_note': 'Response-reported credits and usage endpoint delta are distinct; endpoint counters may lag. Do not report zero cost from a zero counter delta.',
            'timing_note': 'elapsed_seconds is latest notebook execution to save; api_elapsed_seconds includes all 5 ledger requests including the first interrupted notebook run. Old total time has a different scope.',
            'first_attempt_at': records[0]['attempted_at'] if records else None,
            'old_openai_tokens': self.old_log['usage'], 'old_openai_elapsed_seconds': self.old_log['elapsed_seconds'],
            'paid_operations': False, 'full_bodies_stored': 0, 'errors': errors,
            'limitations': ['Publication verified only from prior publisher metadata for proved same article; provider dates remain unverified.',
                'Quality is a conservative heuristic, not proof of complete article coverage.', 'All publisher processing/storage/external permissions remain unknown.',
                'Agency mentions are not proof of independent sources or syndication.', 'Credit delta may include concurrent use of the same account.']}
        safe_save(self.root / 'outputs/logs/news_collection_tavily_test.json', summary)
        return summary

    def charts(self):
        """Dependency-free SVG charts with values and explicit denominators."""
        candidates = self.candidates()
        comparison = self.comparison()
        groups = []
        for m in self.media:
            rows = [c for c in candidates if c['media_id'] == m['media_id']]
            found = next((r for r in self.ledger() if r['kind'] == 'search' and r['identity'] == m['media_id']), {})
            groups.extend([(m['name'] + ' search with hits (1 request)', 100 * ((found.get('response_metadata') or {}).get('result_count', 0) > 0)),
                           (m['name'] + f' raw text ({len(rows)} candidates)', 100 * sum(c['extraction_success'] for c in rows) / max(1, len(rows)))])
        stages = [('Candidates', len(candidates)), ('Raw text returned', sum(c['extraction_success'] for c in candidates)),
                  ('Text quality heuristic', sum(c['text_quality_pass'] for c in candidates)),
                  ('Date/type/relevance verified', sum(c['technical_ready'] for c in candidates)), ('Permission-cleared analysis', sum(c['analysis_ready'] for c in candidates))]
        compared = []
        for method in ('OpenAI', 'Tavily'):
            rows = comparison[comparison.method == method]
            for metric in ('candidate_count', 'extraction_success_count', 'text_quality_pass_count', 'analysis_ready_count'):
                values = rows[metric]
                compared.append((method + ' ' + metric, None if values.isna().all() else int(values.sum())))
        paths = []
        for filename, title, pairs, unit in [('tavily_media_success.svg', 'Search and raw text return rates', groups, '%'),
                ('openai_vs_tavily.svg', 'OpenAI vs Tavily (old quality unavailable)', compared, ' articles'),
                ('tavily_collection_stages.svg', 'Collection stages (permissions kept separate)', stages, ' articles')]:
            maximum = max([v for _, v in pairs if v is not None] + [1])
            height = 90 + len(pairs) * 38
            elements = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{height}" viewBox="0 0 1100 {height}">', '<rect width="100%" height="100%" fill="white"/>',
                        f'<text x="20" y="30" font-family="sans-serif" font-size="20">{escape(title)}</text>']
            for i, (label, value) in enumerate(pairs):
                y = 65 + 38 * i
                elements.append(f'<text x="20" y="{y+16}" font-family="sans-serif" font-size="12">{escape(label)}</text>')
                if value is not None:
                    elements.append(f'<rect x="430" y="{y}" width="{value / maximum * 520:.1f}" height="23" fill="#247a9d"/>')
                shown = 'N/A (not retained)' if value is None else f'{value:g}{unit}'
                elements.append(f'<text x="970" y="{y+16}" font-family="sans-serif" font-size="12">{escape(shown)}</text>')
            elements.append('</svg>')
            path = self.root / 'outputs/evaluation' / filename
            path.write_text('\n'.join(elements))
            paths.append(str(path))
        return paths
