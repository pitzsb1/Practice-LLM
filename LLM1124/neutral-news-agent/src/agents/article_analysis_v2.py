"""V2 isolated experiment. No full article bodies or V1 mutations."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import time

import pandas as pd
from pydantic import ValidationError

from schemas.article import EventConfig
from schemas.article_analysis_v2 import AnalysisOutputV2
from agents.article_analysis import extract_provenance, error_details
from tools.news_search import canonical_url, classify_content, domain_allowed, relevance, run_lock, save_json, utc_now
from tools.article_evidence_v2 import EvidenceStore, MetadataOnlyFetcher, body_permissions_confirmed, text_key


def empty_output():
    return AnalysisOutputV2(title=None, url=None, published_at=None, content_type='unknown', article_summary=None,
        fact_candidates=[], claims=[], interpretations=[], uncertainty=[], limitations=[])


def from_v1(value):
    data = {k: value.get(k) for k in ('title', 'url', 'published_at', 'content_type', 'article_summary', 'uncertainty', 'limitations')}
    data['uncertainty'] = (data['uncertainty'] or [])[:5]
    data['limitations'] = (data['limitations'] or [])[:6]
    for group, limit in [('fact_candidates', 2), ('claims', 2), ('interpretations', 1)]:
        data[group] = []
        for item in value.get(group, [])[:limit]:
            quotes = re.findall(r"[‘“\"']([^’”\"']{3,160})[’”\"']", item.get('evidence_description', ''))
            quote = next((q for q in quotes if len(q.split()) <= 12), None)
            data[group].append({k: item.get(k) for k in ('statement', 'attributed_to', 'evidence_urls', 'evidence_description')}
                               | {'statement_ko': None, 'support_quote': quote, 'evidence_status': 'unverified'})
    return AnalysisOutputV2.model_validate(data)


def validate_v2(content, record, media, event, store):
    data = content.model_dump()
    original = content.url
    sources = record.get('action_sources', []) + record.get('url_citations', [])
    matches = [(s['url'], store.identity(original, s['url'], media['domain'])) for s in sources
               if s.get('url') and domain_allowed(s['url'], media['domain'])] if original else []
    match = next(((u, p) for u, p in matches if p['same_article']), None)
    grounded = bool(match and domain_allowed(original, media['domain']))
    proof = match[1] if match else {'same_article': False, 'basis': 'not_in_actual_search_sources', 'proof': []}
    current_search = record.get('response_status') == 'completed' and any(c.get('status') == 'completed' and (c.get('action') or {}).get('type') == 'search'
                         for c in record.get('web_search_calls', []))
    publication = store.publication(original, media) if grounded else {'published_at': None, 'status': 'unverified', 'evidence': []}
    date_ok = False
    if publication['published_at']:
        day = datetime.fromisoformat(publication['published_at'].replace('Z', '+00:00')).date()
        date_ok = event.start_date <= day <= event.end_date
    # The model's reported date is audit metadata only, never the verified publication field.
    reported_date = data['published_at']
    data['published_at'] = publication['published_at']
    normalized = canonical_url(original or '')
    publisher_canonical = next((s.get('publisher_canonical') for s in store.same_snapshots(original, media)
                                if s.get('publisher_canonical')), None) if grounded else None
    snapshots = store.same_snapshots(original, media) if grounded else []
    trusted_title = next((s['title'] for s in snapshots if s.get('title')), None)
    if trusted_title:
        data['title'] = trusted_title
    event_relevance, relevance_matches = relevance(' '.join([data['title'] or '', content.article_summary or ''] +
        [i.statement for g in (content.fact_candidates, content.claims, content.interpretations) for i in g]), event.relevance_groups)
    relevance_basis = 'same_v1_keyword_groups'
    if any(s.get('event_relevance_status') == 'keyword_match' for s in snapshots):
        event_relevance, relevance_basis = 'keyword_match', 'same_article_stage02_page_filter'
    kind = classify_content(original or '', data.get('title')) if original else 'unknown'
    if kind != 'unknown':
        data['content_type'] = kind
    issues = []
    if not grounded:
        issues.append('article_url_not_grounded_with_publisher_identity_proof')
    if not current_search:
        issues.append('actual_search_not_confirmed')
    if not date_ok:
        issues.append('publisher_publication_date_unverified_or_out_of_range')
    if data['content_type'] != 'news':
        issues.append('ordinary_news_type_unconfirmed')
    if event_relevance != 'keyword_match':
        issues.append('event_relevance_unconfirmed')
    if not data['title']:
        issues.append('title_missing')
    admitted_inference = any(re.search(r'추정했|추정했다|추정하였|추측했|guessed|inferred', s, re.I)
                             for s in content.uncertainty + content.limitations)
    if admitted_inference:
        issues.append('model_admitted_inference_content_rejected')
    checks, verified, quote_words, seen_statements = [], 0, 0, {}
    for group in ('fact_candidates', 'claims', 'interpretations'):
        for i, item in enumerate(getattr(content, group)):
            in_search = bool(item.evidence_urls) and all(any(store.identity(u, s['url'], media['domain'])['same_article']
                         for s in sources if s.get('url') and domain_allowed(s['url'], media['domain'])) for u in item.evidence_urls)
            check = store.verify_statement(item.statement, item.support_quote, item.evidence_urls, original, media)
            words = len((item.support_quote or '').split())
            if quote_words + words > 20:
                check = {'quote_located': False, 'source_statement_link_verified': False, 'reason': 'per_article_quote_budget_exceeded'}
                data[group][i]['support_quote'] = None
            else:
                quote_words += words
            check.update(group=group, index=i, evidence_url_in_actual_search=in_search,
                         independent_fact_verification=False, translation_semantics_verified=False)
            check['source_statement_link_verified'] = bool(check['source_statement_link_verified'] and grounded and in_search and not admitted_inference)
            statement_key = text_key(item.statement)
            if statement_key in seen_statements:
                check.update(source_statement_link_verified=False, reason='duplicate_statement_not_counted_twice',
                             duplicate_of=seen_statements[statement_key])
            else:
                seen_statements[statement_key] = {'group': group, 'index': i}
            verified += int(check['source_statement_link_verified'])
            if not check.get('quote_located'):
                data[group][i]['support_quote'] = None  # Do not persist a fabricated quote as source text.
            if not check['source_statement_link_verified']:
                check.pop('observed_excerpt', None)
            actor = data[group][i]['attributed_to']
            if actor and re.search(r'unknown|anonymous|unnamed|익명|미상|^기사|기사$', actor, re.I):
                data[group][i]['attributed_to'] = None
            checks.append(check)
    enough = not admitted_inference and grounded and current_search and date_ok and event_relevance == 'keyword_match' and data['content_type'] == 'news' and bool(data['title']) and verified > 0
    if admitted_inference:
        data.update(article_summary=None, fact_candidates=[], claims=[], interpretations=[])
        if not trusted_title:
            data['title'] = None
    if verified == 0:
        issues.append('no_independently_observed_source_statement_link')
    if not grounded:
        data.update(url=None, title=None, article_summary=None, published_at=None,
                    fact_candidates=[], claims=[], interpretations=[])
    result = data | {'event_id': event.event_id, 'media_id': media['media_id'], 'media_name': media['name'], 'country': media['country'],
        'article_id': hashlib.sha256(f'{event.event_id}|{media["media_id"]}|{normalized}'.encode()).hexdigest()[:24],
        'original_url': original, 'normalized_url': normalized, 'publisher_canonical_url': publisher_canonical,
        'search_evidence_url': match[0] if match else None, 'reported_published_at_unverified': reported_date,
        'modified_at': publication.get('modified_at'), 'analysis_status': 'partial' if enough else 'insufficient_evidence',
        'evidence_scope': 'publisher_metadata_and_web_search_only',
        'validation': {'article_identified': bool(grounded and data['title']), 'url_verified': grounded,
            'url_identity': proof, 'publication_verified': date_ok, 'publication': publication,
            'event_relevance': event_relevance, 'relevance_matches': relevance_matches, 'relevance_basis': relevance_basis,
            'actual_search': current_search, 'item_checks': checks, 'verified_source_statement_links': verified,
            'model_admitted_inference': admitted_inference,
            'quote_located_count': sum(bool(c['quote_located']) for c in checks),
            'independently_verified_facts': 0, 'issues': issues},
        'limitations_v2': ['No full article body processed, persisted, or transmitted; body permissions are unconfirmed.',
            'Verified literal links concern publisher headlines/meta descriptions, not comprehensive article content.',
            'Korean translations and paraphrase entailment are not automatically verified.',
            'Source-text presence is not independent verification of a real-world event.'], 'analyzed_at': utc_now()}
    return result


class AnalysisExperimentV2:
    def __init__(self, project):
        self.project = Path(project).resolve()
        self.event = EventConfig.model_validate_json((self.project / 'configs/collection_event.json').read_text())
        self.sources = [s for s in json.loads((self.project / 'configs/media_sources.json').read_text())['sources']
                        if s.get('enabled') and s.get('role') == 'perspective_analysis']
        if not self.sources or len(self.sources) > 5:
            raise ValueError('Maximum five perspective sources')
        self.policy = json.loads((self.project / 'configs/collection_policy.json').read_text())
        raw = self.project / 'data/raw/middle_east' / self.event.event_id
        processed = self.project / 'data/processed' / self.event.event_id
        self.directory = processed
        self.v1_results = json.loads((processed / 'article_analyses.json').read_text())
        self.v1_log = json.loads((self.project / 'outputs/logs' / f'article_analysis_{self.event.event_id}.json').read_text())
        self.candidates = json.loads((raw / 'article_candidates.json').read_text())
        self.prompt = (self.project / 'prompts/article_analysis_v2.txt').read_text()
        self.log_path = self.project / 'outputs/logs' / f'article_analysis_v2_{self.event.event_id}.json'
        self.metadata_path = self.project / 'outputs/logs' / f'article_analysis_v2_{self.event.event_id}_metadata.json'
        self.store = EvidenceStore()
        self.store.add_previous(self.candidates)
        self.started = time.perf_counter()
        self.results, self.records, self.plan = [], [], []
        self.identity_diagnostics = []
        self.fingerprint = hashlib.sha256(json.dumps({'event': self.event.model_dump(mode='json'), 'sources': self.sources,
            'prompt': self.prompt, 'schema': AnalysisOutputV2.model_json_schema()}, sort_keys=True).encode()).hexdigest()

    def failure_review(self):
        return pd.DataFrame([{'언론사': a['media_name'], 'V1 상태': a['analysis_status'],
            '기사 URL': a['url'], '날짜': a['published_at'], '원인': a['validation']['issues'],
            '실제 진술 지지 검증 수': a['validation'].get('source_support_verified_count', 0)} for a in self.v1_results])

    def resolve_offline_and_metadata(self, allow_metadata_requests=False):
        """The known failed Hürriyet pair is first evaluated without network evidence."""
        for r in self.v1_log['records']:
            media = next(m for m in self.sources if m['media_id'] == r['media_id'])
            model_url = (r.get('model_output') or {}).get('url')
            if not model_url:
                continue
            source_urls = [s['url'] for s in r.get('action_sources', []) if s.get('url')]
            # AMP syntax identifies probe candidates, never proves identity.
            from urllib.parse import urlsplit
            def amp_probe_shape(u):
                p = urlsplit(canonical_url(u) or '')
                path = re.sub(r'^/amp/', '/', p.path)
                path = re.sub(r'/amp/?$', '', path)
                return p.hostname, path.rstrip('/'), p.query
            amp_candidates = [u for u in source_urls if ('/amp/' in u or u.endswith('/amp/'))
                              and canonical_url(u) != canonical_url(model_url) and amp_probe_shape(u) == amp_probe_shape(model_url)]
            for source_url in amp_candidates:
                self.identity_diagnostics.append({'media_id': media['media_id'], 'first': model_url, 'second': source_url,
                    'offline_before': self.store.identity(model_url, source_url, media['domain'])})
        fetcher = MetadataOnlyFetcher(self.event, self.policy, self.metadata_path)
        if allow_metadata_requests:
            # Probe only unresolved AMP cases whose source was not previously access-blocked.
            for diag in self.identity_diagnostics:
                media = next(m for m in self.sources if m['media_id'] == diag['media_id'])
                previous = [c for c in self.candidates if c['media_id'] == media['media_id']]
                if previous and all(c['extraction_status'] in ('http_403', 'robots_disallowed_or_unverified') for c in previous):
                    diag['probe_status'] = 'prior_access_block_preserved_no_alternate_url_bypass'
                    continue
                if not diag['offline_before']['same_article']:
                    snap = fetcher.fetch(diag['second'], media)
                    if snap not in self.store.snapshots:
                        self.store.snapshots.append(snap)
                    diag['probe_status'] = snap['status']
        for s in fetcher.cache:
            if s not in self.store.snapshots:
                self.store.snapshots.append(s)
        for diag in self.identity_diagnostics:
            media = next(m for m in self.sources if m['media_id'] == diag['media_id'])
            diag['after_publisher_metadata'] = self.store.identity(diag['first'], diag['second'], media['domain'])
            diag['publication_after_identity'] = self.store.publication(diag['first'], media)
        return self.identity_diagnostics

    def trusted_context(self, media):
        context = []
        for c in self.candidates:
            if c['media_id'] != media['media_id']:
                continue
            date = self.store.publication(c['url'], media)
            if date['status'] != 'publisher_publication_verified':
                continue
            if not self.event.start_date <= datetime.fromisoformat(date['published_at'].replace('Z', '+00:00')).date() <= self.event.end_date:
                continue
            context.append({'url': c['url'], 'title': c.get('title'), 'published_at': date['published_at'],
                            'provenance': 'independently_observed_publisher_metadata_only'})
        return context[:2]

    def offline_plan(self):
        self.plan = []
        for media in self.sources:
            old = next(a for a in self.v1_results if a['media_id'] == media['media_id'])
            record = next(r for r in self.v1_log['records'] if r['media_id'] == media['media_id'])
            result = validate_v2(from_v1(old), record, media, self.event, self.store)
            need = result['analysis_status'] != 'partial'
            self.plan.append({'media_id': media['media_id'], 'media_name': media['name'], 'api_needed': need,
                             'offline_result': result, 'reason': result['validation']['issues'],
                             'body_access': 'unconfirmed', 'transient_body_processing': 'unconfirmed',
                             'external_body_transmission': 'unconfirmed', 'body_path_enabled': False})
        return self.plan

    def _request(self, client, media, plan):
        with run_lock(self.log_path.with_suffix('.lock')):
            log = json.loads(self.log_path.read_text()) if self.log_path.exists() else {
                'fingerprint': self.fingerprint, 'event': self.event.model_dump(mode='json'), 'started_at': utc_now(), 'records': []}
            if log['fingerprint'] != self.fingerprint:
                raise ValueError('V2 checkpoint differs; no new request and no overwrite.')
            existing = next((r for r in log['records'] if r['media_id'] == media['media_id']), None)
            if existing:
                return existing
            if sum(r['request_count'] for r in log['records']) >= 5:
                raise RuntimeError('V2 five-request budget exhausted')
            record = {'media_id': media['media_id'], 'media_name': media['name'], 'request_count': 1,
                      'status': 'started', 'usage': None, 'model_output': None, 'error': None,
                      'web_search_calls': [], 'action_sources': [], 'url_citations': [], 'trusted_metadata': self.trusted_context(media),
                      'body_transmitted': False, 'body_permission_gate': False, 'started_at': utc_now()}
            log['records'].append(record)
            save_json(self.log_path, log)
            started = time.perf_counter()
            try:
                if isinstance(getattr(client, 'max_retries', None), int) and client.max_retries != 0:
                    client = client.with_options(max_retries=0)
                # Only whitelisted metadata can enter this context; no raw HTML/body/description input.
                old_hosts = []
                from urllib.parse import urlsplit
                for candidate in self.candidates:
                    if candidate['media_id'] == media['media_id'] and candidate.get('search_reported_date'):
                        try:
                            day = datetime.fromisoformat(candidate['search_reported_date'].replace('Z', '+00:00')).date()
                            if not self.event.start_date <= day <= self.event.end_date:
                                old_hosts.append(urlsplit(candidate['url']).hostname)
                        except ValueError:
                            pass
                exclusions = ' '.join('-site:' + h for h in sorted(set(old_hosts)) if h)
                context = {'event_name': self.event.event_name, 'start_date': str(self.event.start_date),
                    'end_date': str(self.event.end_date), 'domain': media['domain'],
                    'trusted_metadata': record['trusted_metadata'],
                    'search_hint': f'site:{media["domain"]} {self.event.event_name} {self.event.start_date} {self.event.end_date} {exclusions}'}
                response = client.responses.create(model=self.event.model, store=False, reasoning={'effort': 'none'},
                    instructions=self.prompt, input=json.dumps(context, ensure_ascii=False), max_output_tokens=2400,
                    tools=[{'type': 'web_search', 'search_context_size': 'low', 'filters': {'allowed_domains': [media['domain']]}}],
                    tool_choice='required', max_tool_calls=1, include=['web_search_call.action.sources'],
                    text={'format': {'type': 'json_schema', 'name': 'article_analysis_v2',
                                     'schema': AnalysisOutputV2.model_json_schema(), 'strict': True}})
                payload = response.model_dump(mode='json')
                calls, citations, sources = extract_provenance(payload)
                record.update(response_status=response.status, response_model=response.model,
                              web_search_calls=calls, action_sources=sources, url_citations=citations, usage=payload.get('usage'))
                try:
                    parsed = AnalysisOutputV2.model_validate_json(response.output_text)
                    record.update(model_output=parsed.model_dump(), status='schema_valid')
                except (ValidationError, ValueError):
                    record.update(status='invalid_output', error={'type': 'JSONOrSchemaValidationError'})
                record['output_sha256'] = hashlib.sha256(response.output_text.encode()).hexdigest()
            except Exception as exc:
                record.update(status='api_failed', error=error_details(exc))
            record['elapsed_seconds'] = round(time.perf_counter() - started, 3)
            save_json(self.log_path, log)
            return record

    def run_needed(self, client):
        if not self.plan:
            self.offline_plan()
        self.results, self.records = [], []
        for plan, media in zip(self.plan, self.sources):
            if plan['api_needed']:
                record = self._request(client, media, plan)
                result = validate_v2(AnalysisOutputV2.model_validate(record['model_output']) if record.get('model_output') else empty_output(),
                                     record, media, self.event, self.store)
            else:
                record = {'media_id': media['media_id'], 'media_name': media['name'], 'status': 'reused_offline',
                          'request_count': 0, 'usage': None, 'elapsed_seconds': 0}
                result = plan['offline_result']
            self.records.append(record)
            self.results.append(result)
            print(media['name'], result['analysis_status'], 'verified literal links:', result['validation']['verified_source_statement_links'], flush=True)
        return self.results

    def comparison(self):
        rows = []
        for result, media in zip(self.results, self.sources):
            old = next(a for a in self.v1_results if a['media_id'] == media['media_id'])
            v1_record = next(r for r in self.v1_log['records'] if r['media_id'] == media['media_id'])
            v2_record = next(r for r in self.records if r['media_id'] == media['media_id'])
            for version, a, r in [('V1', old, v1_record), ('V2', result, v2_record)]:
                check = a['validation']
                rows.append({'version': version, '언론사': media['name'], '기사 식별': bool(a['title'] and a['url'] and
                        (check.get('url_grounded') if version == 'V1' else check['url_verified'])),
                    '발행일 확인': check.get('date_status') == 'verified_stage02_page_publication_metadata' if version == 'V1' else check['publication_verified'],
                    'URL 검증': check.get('url_grounded') if version == 'V1' else check['url_verified'],
                    '사실 후보': len(a['fact_candidates']), '주장': len(a['claims']), '해석': len(a['interpretations']),
                    '직접 관찰 출처와 진술 연결': check.get('source_support_verified_count', 0) if version == 'V1' else check['verified_source_statement_links'],
                    '분석 상태': a['analysis_status'], 'API 요청': r.get('request_count', 0),
                    '토큰': (r.get('usage') or {}).get('total_tokens', 0), '요청 시간(초)': r.get('elapsed_seconds', 0)})
        return pd.DataFrame(rows)

    def save(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        save_json(self.directory / 'article_analyses_v2.json', self.results)
        comparison = self.comparison()
        comparison.to_csv(self.directory / 'article_analysis_v1_v2_comparison.csv', index=False, encoding='utf-8-sig')
        comparison[comparison.version == 'V2'].to_csv(self.directory / 'article_analysis_summary_v2.csv', index=False, encoding='utf-8-sig')
        log = json.loads(self.log_path.read_text()) if self.log_path.exists() else {'records': []}
        log.update(offline_plan=self.plan, identity_diagnostics=self.identity_diagnostics, metadata_cache=str(self.metadata_path),
            api_request_count=sum(r.get('request_count', 0) for r in self.records), automatic_retries=0,
            usage={k: sum((r.get('usage') or {}).get(k, 0) for r in self.records) for k in ('input_tokens', 'output_tokens', 'total_tokens')},
            completed_search_count=sum(c.get('status') == 'completed' and c.get('action', {}).get('type') == 'search'
                                       for r in self.records for c in r.get('web_search_calls', [])),
            comparison=comparison.to_dict(orient='records'),
            permissions={'body_access': 'unconfirmed', 'transient_body_processing': 'unconfirmed',
                         'external_body_transmission': 'unconfirmed', 'full_bodies_processed': 0,
                         'full_bodies_transmitted': 0, 'full_bodies_stored': 0},
            metric_definition={'verified_source_statement_link': 'Statement itself exactly matches a short, independently observed publisher metadata quote; translation and world-fact truth remain unverified.',
                'not_comparable_as_full_article_analysis': 'Headline/meta-description evidence is narrower than article body evidence; quantity increases alone are not improvement.'})
        log.setdefault('elapsed_seconds', round(time.perf_counter() - self.started, 3))
        log['last_saved_at'] = utc_now()
        assert log['api_request_count'] <= 5
        save_json(self.log_path, log)
        return log
