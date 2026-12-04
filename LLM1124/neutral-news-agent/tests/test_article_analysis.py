"""Offline checks distinguish URL provenance from support and limit API attempts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from pydantic import ValidationError

from schemas.article import EventConfig
from schemas.article_analysis import AnalysisContent
from agents.article_analysis import (ArticleAnalysisRunner, empty_content, extract_provenance,
                                    parse_content, validate_analysis)


URL = 'https://example.com/gaza-ceasefire-agreement'
MEDIA = {'media_id': 'example', 'name': 'Example', 'country': 'Example', 'domain': 'example.com',
         'role': 'perspective_analysis', 'enabled': True}


def event():
    return EventConfig(event_id='test_event', event_name='Gaza ceasefire agreement', start_date='2025-01-15',
        end_date='2025-01-22', relevance_groups=[['gaza'], ['ceasefire'], ['agreement']])


def content(**changes):
    value = empty_content().model_dump()
    value.update(title='Gaza ceasefire agreement announced', url=URL, published_at='2025-01-15',
                 content_type='news', evidence_scope='search_results_only', analysis_status='partial',
                 article_summary='검색에서 확인한 범위의 요약.',
                 fact_candidates=[{'statement': '기사에서 협정 발표를 서술했다.', 'attributed_to': None,
                     'evidence_urls': [URL], 'evidence_description': '검색에서 보고된 기사 내용. 독립 확인되지 않음.',
                     'evidence_status': 'unverified'}])
    value.update(changes)
    return AnalysisContent.model_validate(value)


def record():
    return {'response_status': 'completed', 'action_sources': [{'url': URL}], 'url_citations': [],
            'web_search_calls': [{'status': 'completed', 'action': {'type': 'search'}}], 'error': None}


class FakeClient:
    max_retries = 0
    def __init__(self, reject_strict=False):
        self.calls = []
        self.reject_strict = reject_strict
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.reject_strict and 'text' in kwargs:
            error = RuntimeError('json_schema not supported with web_search')
            error.status_code = 400
            raise error
        payload = {'usage': {'input_tokens': 10, 'output_tokens': 10, 'total_tokens': 20},
                   'output': [{'type': 'web_search_call', 'status': 'completed', 'action': {
                       'type': 'search', 'sources': [{'url': URL}]}}]}
        return SimpleNamespace(status='completed', model='synthetic-model',
            output_text=content().model_dump_json(), model_dump=lambda **kwargs: payload)


def runner_fixture(root):
    raw = root / 'data/raw/middle_east/test_event'
    raw.mkdir(parents=True)
    (raw / 'article_candidates.json').write_text('[]')
    (raw / 'search_results.json').write_text('{"results": []}')
    (root / 'event.json').write_text(event().model_dump_json())
    (root / 'sources.json').write_text(json.dumps({'sources': [{**MEDIA, 'media_id': str(i)} for i in range(5)]}))
    (root / 'prompt.txt').write_text('Synthetic local test prompt')
    return ArticleAnalysisRunner(root, root / 'event.json', root / 'sources.json', root / 'prompt.txt')


class ArticleAnalysisTests(unittest.TestCase):
    def test_url_membership_does_not_verify_statement_support(self):
        result = validate_analysis(content(), record(), MEDIA, event(), [])
        self.assertEqual(result.fact_candidates[0].evidence_status, 'url_grounded_support_unverified')
        self.assertFalse(result.validation['item_checks'][0]['source_support_verified'])
        self.assertEqual(result.validation['independently_verified_fact_count'], 0)
        self.assertEqual(result.analysis_status, 'partial')

    def test_citation_link_is_still_not_independent_support(self):
        c = content()
        r = record()
        r['_output_text'] = c.fact_candidates[0].statement
        r['url_citations'] = [{'url': URL, 'start_index': 0, 'end_index': len(r['_output_text'])}]
        result = validate_analysis(c, r, MEDIA, event(), [])
        self.assertEqual(result.fact_candidates[0].evidence_status, 'citation_linked_support_unverified')
        self.assertFalse(result.validation['item_checks'][0]['source_support_verified'])

    def test_fabricated_article_url_is_not_usable(self):
        result = validate_analysis(content(url='https://example.com/invented'), record(), MEDIA, event(), [])
        self.assertIsNone(result.url)
        self.assertEqual(result.analysis_status, 'insufficient_evidence')
        self.assertIsNone(result.article_summary)
        self.assertEqual(result.fact_candidates, [])

    def test_wrong_domain_rejected_even_if_present_in_sources(self):
        r = record()
        r['action_sources'] = [{'url': 'https://example.com.evil.test/news'}]
        result = validate_analysis(content(url='https://example.com.evil.test/news'), r, MEDIA, event(), [])
        self.assertIsNone(result.url)

    def test_fabricated_item_evidence_never_inherits_article_grounding(self):
        c = content()
        c.fact_candidates[0].evidence_urls = ['https://example.com/invented']
        result = validate_analysis(c, record(), MEDIA, event(), [])
        self.assertEqual(result.fact_candidates[0].evidence_status, 'unsupported_url')
        self.assertEqual(result.analysis_status, 'insufficient_evidence')

    def test_other_article_support_is_not_target_article_support(self):
        c = content()
        other = 'https://example.com/other'
        c.fact_candidates[0].evidence_urls = [other]
        r = record()
        r['action_sources'].append({'url': other})
        result = validate_analysis(c, r, MEDIA, event(), [])
        self.assertEqual(result.fact_candidates[0].evidence_status, 'different_article_unverified')

    def test_missing_evidence_and_unknown_actor_are_explicit(self):
        c = content()
        c.claims = [c.fact_candidates[0].model_copy(update={'attributed_to': 'anonymous official', 'evidence_urls': []})]
        result = validate_analysis(c, record(), MEDIA, event(), [])
        self.assertIsNone(result.claims[0].attributed_to)
        self.assertEqual(result.claims[0].evidence_status, 'missing_evidence')

    def test_out_of_range_and_missing_publication_dates_not_successful(self):
        for day in ('2024-05-31', None, '15/01/2025'):
            self.assertEqual(validate_analysis(content(published_at=day), record(), MEDIA, event(), []).analysis_status,
                             'insufficient_evidence')

    def test_search_date_is_not_independently_verified(self):
        result = validate_analysis(content(), record(), MEDIA, event(), [])
        self.assertEqual(result.validation['date_status'], 'search_reported_in_range_unverified')

    def test_previous_page_date_is_reused_only_for_exact_url(self):
        previous = [{'url': URL, 'media_id': MEDIA['media_id'], 'date_status': 'in_range',
                     'published_at': '2025-01-17T10:00:00', 'publication_evidence': [{'source': 'page'}],
                     'title': 'Gaza ceasefire agreement announced', 'content_type': 'news'}]
        result = validate_analysis(content(published_at=None), record(), MEDIA, event(), previous)
        self.assertEqual(result.published_at, '2025-01-17T10:00:00')
        self.assertEqual(result.validation['date_status'], 'verified_stage02_page_publication_metadata')

    def test_no_real_search_cannot_be_partial(self):
        r = record()
        r['web_search_calls'] = []
        self.assertEqual(validate_analysis(content(), r, MEDIA, event(), []).analysis_status, 'insufficient_evidence')

    def test_incomplete_extra_tool_item_does_not_erase_completed_search(self):
        r = record()
        r['web_search_calls'].append({'status': 'searching', 'action': {'type': 'open_page'}})
        a = validate_analysis(content(), r, MEDIA, event(), [])
        self.assertTrue(a.validation['actual_web_search'])
        self.assertEqual(a.validation['completed_search_count'], 1)
        self.assertEqual(a.validation['incomplete_tool_item_count'], 1)

    def test_explicitly_guessed_content_is_not_published_as_an_analysis(self):
        a = validate_analysis(content(uncertainty=['정확한 기사 제목과 내용 일부는 검색 결과에 기반해 추정했다.']), record(), MEDIA, event(), [])
        self.assertEqual(a.analysis_status, 'insufficient_evidence')
        self.assertIsNone(a.title)
        self.assertIsNone(a.article_summary)
        self.assertEqual(a.fact_candidates, [])
        self.assertEqual(a.validation['rejected_model_item_counts']['fact_candidates'], 1)

    def test_korean_paraphrase_keywords_without_an_extra_model_call(self):
        a = validate_analysis(content(title='Gaza agreement', article_summary='가자지구 휴전 합의를 다룬다.'), record(), MEDIA, event(), [])
        self.assertEqual(a.validation['event_relevance'], 'keyword_match')

    def test_unverified_search_datetime_does_not_assert_clock_precision(self):
        a = validate_analysis(content(published_at='2025-01-15T00:00:00Z'), record(), MEDIA, event(), [])
        self.assertEqual(a.published_at, '2025-01-15')
        self.assertEqual(a.validation['date_status'], 'search_reported_in_range_unverified')

    def test_relative_age_cannot_be_converted_to_requested_publication_day(self):
        c = content()
        c.fact_candidates[0].statement = '기사는 2025년 1월 15일에 게시되었다.'
        c.fact_candidates[0].evidence_description = '검색 결과 Published: 1.9 years ago를 요청 기간에 맞춰 식별함.'
        a = validate_analysis(c, record(), MEDIA, event(), [])
        self.assertIsNone(a.published_at)
        self.assertEqual(a.fact_candidates, [])
        self.assertEqual(a.analysis_status, 'insufficient_evidence')

    def test_article_label_is_not_an_identified_claim_speaker(self):
        c = content()
        c.claims = [c.fact_candidates[0].model_copy(update={'attributed_to': 'Example 기사'})]
        a = validate_analysis(c, record(), MEDIA, event(), [])
        self.assertIsNone(a.claims[0].attributed_to)

    def test_model_insufficient_status_is_not_promoted(self):
        result = validate_analysis(content(analysis_status='insufficient_evidence'), record(), MEDIA, event(), [])
        self.assertEqual(result.analysis_status, 'insufficient_evidence')

    def test_full_body_full_scope_and_verified_fact_labels_rejected(self):
        data = content().model_dump()
        for key, value in [('body_text', 'Whole article'), ('evidence_scope', 'full_article')]:
            with self.assertRaises(ValidationError):
                AnalysisContent.model_validate({**data, key: value})
        data['fact_candidates'][0]['evidence_status'] = 'independently_verified'
        with self.assertRaises(ValidationError):
            AnalysisContent.model_validate(data)

    def test_json_parser_does_not_repair_or_execute(self):
        self.assertEqual(parse_content('```json\n' + content().model_dump_json() + '\n```').url, URL)
        with self.assertRaises(ValidationError):
            parse_content('not JSON')

    def test_source_projection_does_not_persist_tool_page_text(self):
        calls, citations, sources = extract_provenance({'output': [{'type': 'web_search_call',
            'action': {'type': 'search', 'sources': [{'url': URL, 'text': 'A complete copyrighted page'}]}}]})
        self.assertNotIn('text', sources[0])

    def test_rerun_never_adds_calls_and_budget_is_five(self):
        with TemporaryDirectory() as tmp:
            runner = runner_fixture(Path(tmp))
            client = FakeClient()
            runner.run(client)
            runner.run(client)
            self.assertEqual(len(client.calls), 5)
            with self.assertRaises(RuntimeError):
                runner._run_media(client, {**MEDIA, 'media_id': 'sixth'})
            self.assertEqual(len(client.calls), 5)

    def test_unsupported_strict_uses_fallback_only_for_subsequent_outlets(self):
        with TemporaryDirectory() as tmp:
            runner = runner_fixture(Path(tmp))
            client = FakeClient(reject_strict=True)
            runner.run(client)
            self.assertEqual(len(client.calls), 5)
            self.assertEqual(sum('text' in call for call in client.calls), 1)
            self.assertEqual(runner.records[0]['status'], 'api_failed')
            self.assertTrue(all(r['output_mode'] == 'prompt_json_pydantic' for r in runner.records[1:]))


if __name__ == '__main__':
    unittest.main()
