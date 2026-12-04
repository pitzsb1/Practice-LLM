"""Configurable search -> validation -> extraction -> selection -> storage."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time

import pandas as pd

from schemas.article import Article, EventConfig
from tools.article_extractor import ArticleExtractor
from tools.news_search import candidates_from_record, canonical_url, domain_allowed, search_media, save_json, utc_now


def validate_candidates(candidates, sources):
    domains = {m['media_id']: m['domain'] for m in sources}
    seen = {}
    for a in candidates:
        if not domain_allowed(a.url, domains[a.media_id]):
            a.error_message = 'Disallowed candidate domain'
            a.extraction_status = 'invalid_domain'
        grounded = {canonical_url(u) for u in a.evidence_urls}
        if canonical_url(a.url) not in grounded:
            a.error_message = 'Candidate URL not grounded in search evidence'
            a.extraction_status = 'ungrounded_url'
        key = canonical_url(a.url)
        if key in seen:
            a.duplicate_of = seen[key]
        seen[key] = a.article_id
        if not a.title:
            if 'Title missing from search evidence; page metadata required.' not in a.warnings:
                a.warnings.append('Title missing from search evidence; page metadata required.')
    return candidates


def select_articles(candidates, sources):
    seen_urls, seen_bodies = {}, {}
    for a in candidates:
        a.selected = False
        a.selection_reasons = []
        key = canonical_url(a.final_url or a.url)
        if key in seen_urls:
            a.duplicate_of = seen_urls[key]
        else:
            seen_urls[key] = a.article_id
        if a.body_sha256 and a.body_sha256 in seen_bodies:
            a.duplicate_of = seen_bodies[a.body_sha256]
        elif a.body_sha256:
            seen_bodies[a.body_sha256] = a.article_id
        for condition, reason in [
            (not a.title, 'title_unverified'), (a.date_status != 'in_range', 'publication_' + a.date_status),
            (a.relevance_status != 'keyword_match', 'event_relevance_' + a.relevance_status),
            (a.content_type != 'news', 'content_type_' + a.content_type),
            (not a.extraction_succeeded, 'body_extraction_' + a.extraction_status),
            (not a.body_stored, 'body_not_stored_permission_or_access'),
            (a.duplicate_of is not None, 'duplicate_article')]:
            if condition:
                a.selection_reasons.append(reason)
    selected = []
    for media in sources:
        eligible = [a for a in candidates if a.media_id == media['media_id'] and not a.selection_reasons]
        if eligible:
            best = max(eligible, key=lambda a: a.word_count or 0)
            best.selected = True
            best.selection_reasons = ['selected_general_news_date_relevance_body_and_permission_verified']
            selected.append(best)
    return selected


class NewsCollection:
    def __init__(self, project, event_file, sources_file, policy_file):
        self.project = Path(project).resolve()
        self.event = EventConfig.model_validate_json(Path(event_file).read_text())
        all_sources = json.loads(Path(sources_file).read_text())['sources']
        self.sources = [s for s in all_sources if s.get('enabled') and s.get('role') == 'perspective_analysis']
        if len({s['media_id'] for s in self.sources}) != len(self.sources):
            raise ValueError('Duplicate media IDs in configuration')
        if len(self.sources) > self.event.max_search_requests:
            raise ValueError('Enabled perspective sources exceed the five-request budget; update configuration explicitly.')
        if not self.sources:
            raise ValueError('No enabled perspective sources')
        self.policies = json.loads(Path(policy_file).read_text())
        self.output = self.project / 'data/raw/middle_east' / self.event.event_id
        self.output.mkdir(parents=True, exist_ok=True)
        self.log_path = self.project / 'outputs/logs' / f'news_collection_{self.event.event_id}.json'
        self.search_path = self.output / 'search_results.json'
        self.candidates_path = self.output / 'article_candidates.json'
        self.started_at = utc_now()
        self.started_clock = time.perf_counter()
        self.records = []
        self.candidates = []
        self.selected = []
        self.http_log = []
        self.summary = []

    def search(self, client):
        self.records = []
        for media in self.sources:
            record = search_media(client, media, self.event, self.search_path)
            self.records.append(record)
            print(f'{media["name"]}: {record["status"]}; evidence search success={record["success"]}', flush=True)
        return self.records

    def prepare_candidates(self):
        if self.candidates_path.exists():
            self.candidates = [Article.model_validate(a) for a in json.loads(self.candidates_path.read_text())]
            allowed = {m['media_id'] for m in self.sources}
            if any(a.event_id != self.event.event_id or a.media_id not in allowed for a in self.candidates):
                raise ValueError('Existing candidate file does not match this event/source configuration.')
        else:
            media_by_id = {s['media_id']: s for s in self.sources}
            for record in self.records:
                if record['success']:
                    self.candidates.extend(candidates_from_record(record, media_by_id[record['media_id']], self.event))
        validate_candidates(self.candidates, self.sources)
        self._save_candidates()
        return self.candidates

    def _save_candidates(self):
        # Revalidate all objects before any disk write, including the no-unlicensed-body invariant.
        values = [Article.model_validate(a.model_dump()).model_dump(mode='json') for a in self.candidates]
        save_json(self.candidates_path, values)

    def extract(self):
        extractor = ArticleExtractor(self.event, self.policies)
        media_by_id = {s['media_id']: s for s in self.sources}
        for i, a in enumerate(self.candidates):
            if a.extraction_status != 'not_attempted' or a.duplicate_of:
                continue
            a.extraction_status = 'started'
            self._save_candidates()
            self.candidates[i] = extractor.extract(a, media_by_id[a.media_id])
            self._save_candidates()
            print(f'{a.media_name}: {self.candidates[i].extraction_status}', flush=True)
        self.http_log = extractor.http_log
        return self.candidates

    def assess(self):
        self.selected = select_articles(self.candidates, self.sources)
        self._save_candidates()
        self.summary = []
        records = {r['media_id']: r for r in self.records}
        for media in self.sources:
            rows = [a for a in self.candidates if a.media_id == media['media_id']]
            chosen = next((a for a in self.selected if a.media_id == media['media_id']), None)
            record = records.get(media['media_id'], {})
            failures = sorted({reason for a in rows for reason in a.selection_reasons
                               if not reason.startswith('selected_')})
            if not rows:
                failures.append('no_grounded_candidates' if record.get('success') else 'search_failed_or_unverified')
            self.summary.append({
                'media_id': media['media_id'], '언론사': media['name'], '국가': media['country'],
                '검색 성공 여부': record.get('success', False), '기사 후보 수': len(rows),
                '본문 추출 시도 수': sum(a.extraction_attempted for a in rows),
                '본문 추출 성공 수': sum(a.extraction_succeeded for a in rows),
                '본문 추출 성공 여부': any(a.extraction_succeeded for a in rows),
                '본문 저장 수': sum(a.body_stored for a in rows), '최종 선정 기사 수': int(chosen is not None),
                '최종 선정 기사 제목': chosen.title if chosen else None,
                '발행일': chosen.published_at if chosen else None, '본문 단어 수': chosen.word_count if chosen else None,
                '원문 URL': chosen.url if chosen else None, '실패 원인': '; '.join(failures) if not chosen else None,
                '날짜 확인 수': sum(a.date_status == 'in_range' for a in rows),
                '중복 기사 수': sum(a.duplicate_of is not None for a in rows),
                '통신사 재인용 탐지 수': sum(a.syndication_status == 'detected' for a in rows)})
        return pd.DataFrame(self.summary)

    def errors(self):
        errors = [{'stage': 'search', 'media_id': r['media_id'], 'status': r['status'], 'error': r.get('error')}
                  for r in self.records if not r['success']]
        errors.extend({'stage': 'candidate', 'media_id': a.media_id, 'article_id': a.article_id,
                       'url': a.url, 'status': a.extraction_status, 'error': a.error_message,
                       'selection_reasons': a.selection_reasons}
                      for a in self.candidates if not a.selected)
        return errors

    def save(self):
        if not self.summary:
            self.assess()
        self._save_candidates()
        save_json(self.output / 'articles.json', [a.model_dump(mode='json') for a in self.selected])
        # CSV is metadata only, never a second full-text storage location.
        rows = [{k: v for k, v in a.model_dump(mode='json').items() if k != 'body_text'} for a in self.candidates]
        for row in rows:
            for key, value in list(row.items()):
                if isinstance(value, (dict, list)):
                    row[key] = json.dumps(value, ensure_ascii=False)
        columns = [k for k in Article.model_fields if k != 'body_text']
        pd.DataFrame(rows, columns=columns).to_csv(self.output / 'article_metadata.csv', index=False, encoding='utf-8-sig')
        save_json(self.output / 'collection_errors.json', self.errors())
        candidate_count = len(self.candidates)
        success_count = sum(a.extraction_succeeded for a in self.candidates)
        attempts = sum(a.extraction_attempted for a in self.candidates)
        usage = {k: sum((r.get('usage') or {}).get(k, 0) or 0 for r in self.records)
                 for k in ('input_tokens', 'output_tokens', 'total_tokens')}
        syndicated = {}
        for a in self.candidates:
            if a.syndication_agency:
                agency = a.syndication_agency.casefold()
                agency = 'associated press' if agency == 'ap' else agency
                syndicated.setdefault(agency, []).append({'article_id': a.article_id, 'media_id': a.media_id, 'url': a.url})
        log = {'event': self.event.model_dump(mode='json'), 'started_at': self.started_at,
               'finished_at': utc_now(), 'elapsed_seconds': round(time.perf_counter() - self.started_clock, 3),
               'model': self.event.model, 'api_request_count': sum(r.get('request_count', 0) for r in self.records),
               'tool_call_count': sum(r.get('tool_call_count', 0) for r in self.records),
               'automatic_retries': 0, 'usage': usage, 'summary': self.summary,
               'candidate_count': candidate_count, 'extraction_success_count': success_count,
               'extraction_attempt_count': attempts, 'selected_article_count': len(self.selected),
               'search_success_rate': sum(r['success'] for r in self.records) / len(self.sources),
               'collection_success_rate': len(self.selected) / len(self.sources),
               'extraction_success_rate_all_candidates': success_count / candidate_count if candidate_count else None,
               'extraction_success_rate_attempted': success_count / attempts if attempts else None,
               'http_requests': self.http_log, 'errors': self.errors(), 'syndication_groups': syndicated,
               'limitations': ['Keyword relevance is a collection filter, not factual verification or framing analysis.',
                  'Publication dates require explicit page publication metadata; search-reported dates remain unverified.',
                  'Unconfirmed full-text storage permission produces metadata-only records.',
                  'No detected agency credit does not establish independence; syndicated articles are not independent corroboration.',
                  'Search discovery does not establish full-text access or completeness.'],
               'output_directory': str(self.output)}
        if self.log_path.exists():
            prior = json.loads(self.log_path.read_text())
            log['started_at'] = prior['started_at']
            log['elapsed_seconds'] = prior['elapsed_seconds']
            log['http_requests'] = prior.get('http_requests', []) + self.http_log
            if 'supplemental_metadata_validation' in prior:
                log['supplemental_metadata_validation'] = prior['supplemental_metadata_validation']
        save_json(self.log_path, log)
        # Output sanity checks do not call any network service.
        persisted = json.loads((self.output / 'articles.json').read_text())
        assert len(persisted) <= len(self.sources)
        assert log['api_request_count'] <= 5 and log['tool_call_count'] <= 5
        assert all(a['body_text'] and a['storage_permission'] == 'confirmed' for a in persisted)
        return log
