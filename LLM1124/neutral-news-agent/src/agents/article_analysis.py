"""One-request-per-outlet search analysis with conservative evidence validation."""
from datetime import datetime
import hashlib
import inspect
import json
from pathlib import Path
import re
import time

import pandas as pd
from pydantic import ValidationError

from schemas.article import EventConfig
from schemas.article_analysis import AnalysisContent, ArticleAnalysis
from tools.news_search import canonical_url, classify_content, domain_allowed, redact, relevance, run_lock, safe_error, save_json, utc_now


DOCS = [
    'https://developers.openai.com/api/docs/guides/structured-outputs',
    'https://developers.openai.com/api/docs/guides/tools-web-search',
    'https://developers.openai.com/api/docs/models/gpt-5.4-mini']
VALIDATION_VERSION = '03.4'


def empty_content():
    return AnalysisContent(title=None, url=None, published_at=None, content_type='unknown',
        evidence_scope='insufficient_evidence', analysis_status='insufficient_evidence', article_summary=None,
        fact_candidates=[], claims=[], interpretations=[], key_actors=[], uncertainty=[], limitations=[])


def parse_content(text):
    """Parse only a single JSON object (or a JSON fence), never repair or eval."""
    text = text.strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    return AnalysisContent.model_validate_json(text)


def extract_provenance(payload):
    calls, citations, sources = [], [], []
    for item in payload.get('output', []):
        if item.get('type') == 'web_search_call':
            action = item.get('action') or {}
            projected_sources = [{k: s[k] for k in ('type', 'url', 'title') if k in s}
                                 for s in action.get('sources') or []]
            clean_action = {k: v for k, v in action.items() if k in ('type', 'query', 'queries', 'url', 'pattern')}
            clean_action['sources'] = projected_sources
            calls.append({'id': item.get('id'), 'status': item.get('status'), 'action': clean_action})
            sources.extend(projected_sources)
        elif item.get('type') == 'message':
            for content in item.get('content', []):
                citations.extend({k: a[k] for k in ('type', 'url', 'title', 'start_index', 'end_index') if k in a}
                                 for a in content.get('annotations', []) if a.get('type') == 'url_citation')
    return calls, citations, sources


def error_details(exc):
    """Store useful error codes without exception strings, request headers or secrets."""
    result = safe_error(exc)
    body = getattr(exc, 'body', None)
    if isinstance(body, dict):
        err = body.get('error', body)
        if isinstance(err, dict):
            for key in ('code', 'param', 'type'):
                if isinstance(err.get(key), str):
                    result['api_' + key] = err[key]
    return result


def structured_incompatible(exc):
    # Exception text is inspected only in memory; never written to logs.
    text = str(exc).casefold()
    return (getattr(exc, 'status_code', None) == 400 and
            any(s in text for s in ('json_schema', 'structured output', 'text.format', 'response_format')) and
            any(s in text for s in ('not supported', 'unsupported', 'incompatible', 'not allowed')))


def _citation_linked(item, citations, output_text, selected_url):
    """A citation span links output text; it still does not verify publisher support."""
    needle = item.statement
    position = output_text.find(needle)
    if position < 0:
        return False
    end = position + len(needle)
    return any(canonical_url(c.get('url', '')) == selected_url and isinstance(c.get('start_index'), int)
        and isinstance(c.get('end_index'), int) and c['start_index'] < end and c['end_index'] > position
        for c in citations)


def validate_analysis(content, record, media, event, previous_candidates):
    """Separate URL membership, claim linkage, dates and independent verification."""
    data = content.model_dump()
    issues, item_checks = [], []
    sources, citations = record.get('action_sources', []), record.get('url_citations', [])
    evidence = {canonical_url(s.get('url', '')) for s in sources + citations}
    evidence.discard(None)
    url = canonical_url(content.url) if content.url else None
    grounded = bool(url and url in evidence and domain_allowed(url, media['domain']))
    if not grounded:
        issues.append('article_url_missing_ungrounded_or_wrong_domain')
        # Rejected model URL is retained only in the bounded request log, not as a usable article link.
        data['url'] = None
    else:
        data['url'] = url
    calls = record.get('web_search_calls', [])
    completed_searches = [c for c in calls if c.get('status') == 'completed' and (c.get('action') or {}).get('type') == 'search']
    incomplete_calls = [c for c in calls if c.get('status') != 'completed']
    tool_ok = record.get('response_status') == 'completed' and bool(completed_searches)
    if not tool_ok:
        issues.append('actual_completed_web_search_not_confirmed')
    if incomplete_calls:
        issues.append('additional_incomplete_tool_items_observed_not_counted_as_completed_searches')
    type_hint = classify_content(url or '', content.title)
    if type_hint != 'unknown':
        data['content_type'] = type_hint
    if data['content_type'] != 'news':
        issues.append('ordinary_news_type_unconfirmed_or_excluded')
    if not content.title or not content.title.strip():
        issues.append('title_missing')
    date_status = 'unverified'
    prior = next((a for a in previous_candidates if canonical_url(a.get('url', '')) == url
                  and a.get('media_id') == media['media_id'] and a.get('date_status') == 'in_range'
                  and a.get('publication_evidence')), None)
    if prior:
        data['published_at'] = prior['published_at']
        date_status = 'verified_stage02_page_publication_metadata'
        if prior.get('content_type') == 'news' and data['content_type'] == 'unknown':
            data['content_type'] = 'news'
        if prior.get('title'):
            data['title'] = prior['title']
        if prior.get('content_type') == 'news':
            issues = [i for i in issues if i != 'ordinary_news_type_unconfirmed_or_excluded']
    if data['published_at']:
        try:
            if not re.match(r'^\d{4}-\d{2}-\d{2}(?:$|[T ])', data['published_at']):
                raise ValueError('Ambiguous date')
            day = datetime.fromisoformat(data['published_at'].replace('Z', '+00:00')).date()
            if not event.start_date <= day <= event.end_date:
                date_status = 'out_of_range'
                issues.append('publication_outside_event_period')
            elif date_status == 'unverified':
                date_status = 'search_reported_in_range_unverified'
                # Search-reported clock time/timezone is not established; retain date precision only.
                data['published_at'] = day.isoformat()
                issues.append('publication_date_not_independently_confirmed')
        except (ValueError, TypeError):
            date_status = 'invalid'
            data['published_at'] = None
            issues.append('invalid_publication_date')
    else:
        issues.append('publication_date_missing')
    relative_date_items = []
    if not prior:
        # Relative ages cannot establish an exact publication day inside the requested period.
        for group in ('fact_candidates', 'claims', 'interpretations'):
            retained = []
            for index, item in enumerate(getattr(content, group)):
                if re.search(r'\b(?:years?|months?|weeks?|days?)\s+ago(?![A-Za-z])|\d+\s*(?:년|개월|주|일)\s*전', item.evidence_description, re.I):
                    if re.search(r'\b20\d{2}\b|\d{1,2}월|게시|발행|published', item.statement, re.I):
                        relative_date_items.append({'group': group, 'index': index, 'reason': 'relative_age_does_not_establish_exact_publication_date'})
                        continue
                retained.append(item)
            if len(retained) != len(getattr(content, group)):
                content = content.model_copy(update={group: retained})
                data[group] = [i.model_dump() for i in retained]
        if relative_date_items:
            data['published_at'] = None
            date_status = 'unverified'
            issues.append('relative_search_age_cannot_establish_publication_date')
    relevant, matched = relevance(' '.join([data['title'] or '', content.article_summary or '']), event.relevance_groups)
    relevance_basis = 'title_and_model_summary_keyword_filter'
    # Korean paraphrases should not fail solely because the configured keyword is English.
    # This is a lexical filter, not a semantic verification or another model call.
    bilingual = {'ceasefire': ['휴전'], 'cease-fire': ['휴전'], 'truce': ['휴전'],
                 'agreement': ['합의', '협정'], 'deal': ['합의', '협정'], 'hostage': ['인질']}
    analysis_text = ' '.join([data['title'] or '', content.article_summary or '']).casefold()
    for i, group in enumerate(event.relevance_groups):
        if not matched[i]:
            matched[i] = list({alias for term in group for alias in bilingual.get(term.casefold(), []) if alias in analysis_text})
    if all(matched):
        relevant = 'keyword_match'
        relevance_basis = 'bilingual_title_and_model_summary_keyword_filter'
    if prior and prior.get('relevance_status') == 'keyword_match':
        relevant = 'keyword_match'
        matched = prior.get('relevance_matches', matched)
        relevance_basis = 'stage02_page_keyword_filter'
    if relevant != 'keyword_match':
        issues.append('event_relevance_unconfirmed')
    admitted_inference = any(re.search(r'추정했|추정했다|추정하였|추측했|guessed|inferred', v, re.I)
                             for v in content.uncertainty + content.limitations)
    if admitted_inference:
        issues.append('model_admitted_inference_content_rejected')
    supporting_items = 0
    for group in ('fact_candidates', 'claims', 'interpretations'):
        for index, item in enumerate(getattr(content, group)):
            entry = data[group][index]
            actor = entry['attributed_to']
            if actor is not None and (not actor.strip() or re.search(r'unknown|anonymous|unnamed|unidentified|미상|불명|익명|알 수 없|^기사|기사$|\barticle\b', actor, re.I)):
                entry['attributed_to'] = None
            urls = [canonical_url(u) for u in item.evidence_urls]
            in_search = bool(urls) and all(u and u in evidence and domain_allowed(u, media['domain']) for u in urls)
            same_article = bool(grounded and urls and all(u == url for u in urls))
            if not urls:
                status = 'missing_evidence'
            elif not in_search:
                status = 'unsupported_url'
            elif not same_article:
                status = 'different_article_unverified'
            elif _citation_linked(item, citations, record.get('_output_text', ''), url):
                status = 'citation_linked_support_unverified'
                supporting_items += 1
            else:
                status = 'url_grounded_support_unverified'
                supporting_items += 1
            entry['evidence_status'] = status  # Never trust a model's support label.
            item_checks.append({'group': group, 'index': index, 'url_in_search': in_search,
                'same_article': same_article, 'evidence_status': status,
                'attribution_status': 'model_reported_unverified' if entry['attributed_to'] else 'unknown',
                'classification_review_required': group in ('fact_candidates', 'claims') and bool(re.search(
                    r'전망|예상|가능성|수 있|\b(could|may|might|potentially)\b', item.statement, re.I)),
                'source_support_verified': False, 'independently_verified_fact': False})
    data['evidence_scope'] = 'search_results_only' if grounded and tool_ok else 'insufficient_evidence'
    rejected_counts = {}
    rejected_checks = []
    if admitted_inference or not grounded:
        rejected_counts = {group: len(data[group]) for group in ('fact_candidates', 'claims', 'interpretations')}
        rejected_checks = item_checks
        item_checks = []
        for group in ('fact_candidates', 'claims', 'interpretations', 'key_actors'):
            data[group] = []
        data['article_summary'] = None
        if not grounded or any('제목' in v and re.search(r'추정|추측', v) for v in content.uncertainty + content.limitations):
            data['title'] = None
        if not grounded:
            data['published_at'] = None
            date_status = 'unverified'
    enough = (not admitted_inference and content.analysis_status != 'insufficient_evidence' and grounded and tool_ok and data['title'] and data['content_type'] == 'news'
              and date_status not in ('unverified', 'invalid', 'out_of_range')
              and relevant == 'keyword_match' and supporting_items > 0)
    data['analysis_status'] = 'partial' if enough else 'insufficient_evidence'
    common_limit = 'URL membership/citation linkage does not verify that the publisher supports each statement; all statement support remains unverified.'
    data['limitations'] = list(dict.fromkeys(data['limitations'] + [common_limit,
        'Search-accessible evidence only; no full article body stored or full-article analysis asserted.']))
    if 'publication_date_not_independently_confirmed' in issues:
        data['limitations'].append('발행일은 검색 기반 모델 보고이며 원 출처의 게시 메타데이터로 독립 확인되지 않았다.')
    data['validation'] = {'schema_valid': True, 'url_grounded': grounded, 'actual_web_search': tool_ok,
        'date_status': date_status, 'event_relevance': relevant, 'relevance_matches': matched, 'relevance_basis': relevance_basis,
        'content_type_basis': 'stage02_page' if prior and prior.get('content_type') == 'news' else 'model_reported_and_url_rules_unverified',
        'metadata_title_status': 'stage02_page' if prior and prior.get('title') else 'search_model_reported_unverified',
        'issues': issues, 'item_checks': item_checks, 'rejected_model_item_counts': rejected_counts,
        'rejected_relative_date_items': relative_date_items,
        'rejected_item_checks': rejected_checks, 'validation_version': VALIDATION_VERSION,
        'completed_search_count': len(completed_searches), 'incomplete_tool_item_count': len(incomplete_calls),
        'independently_verified_fact_count': 0,
        'source_support_verified_count': 0, 'citation_count': len(citations), 'action_source_count': len(sources)}
    # Application-added limitations do not share the model's max-items limit.
    data['limitations'] = data['limitations'][:8]
    identity = url or media['media_id'] + ':no_article'
    data.update(article_id=hashlib.sha256(f'{event.event_id}|{media["media_id"]}|{identity}'.encode()).hexdigest()[:24],
        event_id=event.event_id, media_id=media['media_id'], media_name=media['name'], country=media['country'],
        analyzed_at=utc_now(), error=record.get('error'))
    return ArticleAnalysis.model_validate(data)


class ArticleAnalysisRunner:
    def __init__(self, project, event_file, sources_file, prompt_file):
        self.project = Path(project).resolve()
        self.event = EventConfig.model_validate_json(Path(event_file).read_text())
        self.sources = [s for s in json.loads(Path(sources_file).read_text())['sources']
                        if s.get('enabled') and s.get('role') == 'perspective_analysis']
        if not self.sources or len(self.sources) > 5 or len({s['media_id'] for s in self.sources}) != len(self.sources):
            raise ValueError('Expect one to five unique perspective-analysis sources.')
        self.prompt = Path(prompt_file).read_text(encoding='utf-8')
        raw = self.project / 'data/raw/middle_east' / self.event.event_id
        self.previous_candidates = json.loads((raw / 'article_candidates.json').read_text())
        self.previous_searches = json.loads((raw / 'search_results.json').read_text())
        self.directory = self.project / 'data/processed' / self.event.event_id
        self.log_path = self.project / 'outputs/logs' / f'article_analysis_{self.event.event_id}.json'
        self.lock_path = self.log_path.with_suffix('.lock')
        self.records = []
        self.results = []
        self.started_clock = time.perf_counter()
        self.fingerprint = hashlib.sha256(json.dumps({'event': self.event.model_dump(mode='json'),
            'sources': self.sources, 'prompt': self.prompt, 'schema': AnalysisContent.model_json_schema()},
            sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def sdk_capabilities(self):
        from openai.resources.responses import Responses
        params = inspect.signature(Responses.create).parameters
        return {'sdk_text_format_argument': 'text' in params, 'sdk_tools_argument': 'tools' in params,
                'sdk_parse_helper': hasattr(Responses, 'parse'),
                'structured_schema_available': True,
                'combined_web_search_json_schema': 'runtime_verification_in_first_authorized_request',
                'fallback_policy': 'If combination explicitly rejected, no retry for that outlet; subsequent outlets use prompt JSON + Pydantic.',
                'official_docs': DOCS}

    def candidate_hints(self, media):
        hints = []
        for a in self.previous_candidates:
            if a['media_id'] != media['media_id'] or not domain_allowed(a['url'], media['domain']):
                continue
            reported = a.get('search_reported_date')
            try:
                stale_report = reported and not self.event.start_date <= datetime.fromisoformat(reported.replace('Z', '+00:00')).date() <= self.event.end_date
            except (TypeError, ValueError):
                stale_report = False
            if stale_report or a.get('date_status') == 'out_of_range':
                continue
            hints.append({k: a.get(k) for k in ('url', 'title', 'published_at', 'date_status', 'content_type')})
        return sorted(hints, key=lambda h: h.get('date_status') != 'in_range')[:2]

    def _run_media(self, client, media):
        with run_lock(self.lock_path):
            log = json.loads(self.log_path.read_text()) if self.log_path.exists() else {
                'event': self.event.model_dump(mode='json'), 'fingerprint': self.fingerprint,
                'started_at': utc_now(), 'capabilities': self.sdk_capabilities(), 'records': [], 'automatic_retries': 0}
            if log['fingerprint'] != self.fingerprint:
                raise ValueError('Existing analysis run parameters differ; checkpoint preserved and no API request sent.')
            existing = next((r for r in log['records'] if r['media_id'] == media['media_id']), None)
            if existing:
                return existing
            if len(log['records']) >= 5:
                raise RuntimeError('Five-request analysis budget exhausted.')
            mode = 'prompt_json_pydantic' if log.get('structured_combination_rejected') else 'strict_json_schema'
            record = {'media_id': media['media_id'], 'media_name': media['name'], 'attempted': True,
                'request_count': 1, 'status': 'started', 'response_status': None, 'response_model': None,
                'output_mode': mode, 'allowed_domains': [media['domain']], 'candidate_hints': self.candidate_hints(media),
                'web_search_calls': [], 'url_citations': [], 'action_sources': [], 'tool_call_count': 0,
                'model_output': None, 'schema_valid': False, 'usage': None, 'error': None,
                'started_at': utc_now()}
            log['records'].append(record)
            save_json(self.log_path, log)
            started = time.perf_counter()
            schema = AnalysisContent.model_json_schema()
            request = {'model': self.event.model, 'store': False, 'reasoning': {'effort': 'none'},
                'tools': [{'type': 'web_search', 'search_context_size': 'low', 'filters': {'allowed_domains': [media['domain']]}}],
                'tool_choice': 'required', 'max_tool_calls': 1, 'include': ['web_search_call.action.sources'],
                'max_output_tokens': 3000, 'instructions': self.prompt,
                'input': json.dumps({'event': self.event.event_name, 'start_date': str(self.event.start_date),
                    'end_date': str(self.event.end_date), 'outlet_name': media['name'], 'domain': media['domain'],
                    'candidate_hints_not_proof': record['candidate_hints'], 'json_schema': schema}, ensure_ascii=False)}
            if mode == 'strict_json_schema':
                request['text'] = {'format': {'type': 'json_schema', 'name': 'article_analysis', 'schema': schema, 'strict': True}}
            try:
                if isinstance(getattr(client, 'max_retries', None), int) and client.max_retries != 0:
                    client = client.with_options(max_retries=0)
                response = client.responses.create(**request)
                payload = response.model_dump(mode='json')
                calls, citations, sources = extract_provenance(payload)
                record.update(response_status=response.status, response_model=response.model,
                    web_search_calls=calls, url_citations=citations, action_sources=sources, tool_call_count=len(calls),
                    usage=payload.get('usage'), output_text_sha256=hashlib.sha256(response.output_text.encode()).hexdigest(),
                    output_text_characters=len(response.output_text), incomplete_details=payload.get('incomplete_details'))
                record['domain_checks'] = [{'url': e['url'], 'allowed': domain_allowed(e['url'], media['domain'])}
                                          for e in citations + sources if e.get('url')]
                try:
                    content = parse_content(response.output_text)
                    record.update(model_output=content.model_dump(), schema_valid=True, status='parsed')
                    # This field exists only in memory for span checks; it is removed before persistence.
                    record['_output_text'] = response.output_text
                    validated = validate_analysis(content, record, media, self.event, self.previous_candidates)
                    record['validated_result'] = validated.model_dump(mode='json')
                    record['validation_version'] = VALIDATION_VERSION
                    record.pop('_output_text', None)
                    if mode == 'strict_json_schema':
                        log['combined_structured_output_confirmed'] = True
                except (ValidationError, ValueError) as exc:
                    record.update(status='invalid_output', error={'type': type(exc).__name__,
                        'message': 'Output did not satisfy JSON/schema/business rules; no repair request sent.'})
            except Exception as exc:
                record.update(status='api_failed', error=error_details(exc))
                if mode == 'strict_json_schema' and structured_incompatible(exc):
                    log['structured_combination_rejected'] = True
                    log['capabilities']['combined_web_search_json_schema'] = 'explicit_api_rejection'
            record.pop('_output_text', None)
            if 'validated_result' not in record:
                record['validated_result'] = validate_analysis(empty_content(), record, media, self.event,
                                                               self.previous_candidates).model_dump(mode='json')
            record['elapsed_seconds'] = round(time.perf_counter() - started, 3)
            record['finished_at'] = utc_now()
            save_json(self.log_path, log)
            return record

    def run(self, client):
        self.records = []
        for media in self.sources:
            record = self._run_media(client, media)
            if record.get('validation_version') != VALIDATION_VERSION:
                content = AnalysisContent.model_validate(record['model_output']) if record.get('model_output') else empty_content()
                record['validated_result'] = validate_analysis(content, record, media, self.event,
                                                               self.previous_candidates).model_dump(mode='json')
                record['validation_version'] = VALIDATION_VERSION
            self.records.append(record)
            print(f'{media["name"]}: {record["status"]}, {record["validated_result"]["analysis_status"]}', flush=True)
        self.results = [ArticleAnalysis.model_validate(r['validated_result']) for r in self.records]
        return self.results

    def summary(self):
        rows = []
        for a in self.results:
            urls = {canonical_url(u) for group in (a.fact_candidates, a.claims, a.interpretations) for item in group for u in item.evidence_urls}
            urls.discard(None)
            rows.append({'언론사': a.media_name, '기사 제목': a.title, '발행일': a.published_at,
                '사실 후보 수': len(a.fact_candidates), '주장 수': len(a.claims), '해석 수': len(a.interpretations),
                '근거 URL 수': len(urls), '분석 상태': a.analysis_status, '근거 범위': a.evidence_scope,
                '날짜 검증': a.validation['date_status'], '주요 제한 사항': '; '.join(a.limitations), 'URL': a.url})
        return pd.DataFrame(rows)

    def save(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        save_json(self.directory / 'article_analyses.json', [a.model_dump(mode='json') for a in self.results])
        self.summary().to_csv(self.directory / 'article_analysis_summary.csv', index=False, encoding='utf-8-sig')
        with run_lock(self.lock_path):
            log = json.loads(self.log_path.read_text())
            log['records'] = self.records
            log['api_request_count'] = sum(r['request_count'] for r in log['records'])
            log['tool_call_count'] = sum(r.get('tool_call_count', 0) for r in log['records'])
            log['completed_search_count'] = sum(c.get('status') == 'completed' and (c.get('action') or {}).get('type') == 'search'
                                               for r in log['records'] for c in r.get('web_search_calls', []))
            log['incomplete_tool_item_count'] = sum(c.get('status') != 'completed'
                                                    for r in log['records'] for c in r.get('web_search_calls', []))
            log['usage'] = {k: sum((r.get('usage') or {}).get(k, 0) or 0 for r in log['records'])
                            for k in ('input_tokens', 'output_tokens', 'total_tokens')}
            log.setdefault('elapsed_seconds', round(time.perf_counter() - self.started_clock, 3))
            log.setdefault('finished_at', utc_now())
            log['last_saved_at'] = utc_now()
            log['summary'] = self.summary().where(self.summary().notna(), None).to_dict(orient='records')
            log['validation_summary'] = {'schema_valid_records': sum(r['schema_valid'] for r in log['records']),
                'partial': sum(a.analysis_status == 'partial' for a in self.results),
                'insufficient_evidence': sum(a.analysis_status == 'insufficient_evidence' for a in self.results),
                'independently_verified_facts': 0, 'source_support_verified': 0,
                'full_articles_stored': 0}
            assert log['api_request_count'] <= 5
            save_json(self.log_path, log)
            return log
