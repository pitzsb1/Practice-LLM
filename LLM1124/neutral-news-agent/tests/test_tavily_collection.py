"""Offline tests: no real credentials, API calls, or article fixtures on disk."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from tools.tavily_search import TavilyBudget, sanitized, safe_save, search_parameters
from tools.tavily_extract import plan_extract, extract_once
from tools.tavily_collection import TavilyCollection, explicit_date, text_metrics, apply_readiness, validate_metadata
from tools.article_evidence_v2 import EvidenceStore
from schemas.article import EventConfig


class TavilyOfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'ledger.json'
        self.budget = TavilyBudget(self.path)

    def test_search_budget_and_replay(self):
        calls = []
        for i in range(5):
            self.budget.run('search', str(i), {}, lambda: calls.append(1) or {'success': True})
        self.budget.run('search', '0', {}, lambda: self.fail('replayed request'))
        self.assertEqual(len(calls), 5)
        with self.assertRaises(RuntimeError):
            self.budget.run('search', '6', {}, lambda: {})

    def test_failed_call_not_retried(self):
        self.budget.run('search', 'x', {}, lambda: {'success': False})
        result = self.budget.run('search', 'x', {}, lambda: self.fail('retry'))
        self.assertEqual(result['status'], 'failed')

    def test_started_call_not_retried(self):
        with self.assertRaises(RuntimeError):
            self.budget.run('search', 'x', {}, lambda: (_ for _ in ()).throw(RuntimeError('interrupted')))
        self.assertEqual(self.budget.run('search', 'x', {}, lambda: self.fail('retry'))['status'], 'started')

    def test_parameters_cannot_change_on_replay(self):
        self.budget.run('search', 'x', {}, lambda: {'success': True})
        with self.assertRaises(ValueError):
            self.budget.run('search', 'x', {'changed': True}, lambda: {})

    def test_extract_budget_urls_and_requests(self):
        self.budget.run('extract', 'a', {'urls': ['a', 'b', 'c']}, lambda: {'success': True})
        with self.assertRaises(RuntimeError):
            self.budget.run('extract', 'dup', {'urls': ['a']}, lambda: {})
        with self.assertRaises(RuntimeError):
            self.budget.run('extract', 'over', {'urls': ['d', 'e', 'f']}, lambda: {})
        self.budget.run('extract', 'b', {'urls': ['d', 'e']}, lambda: {'success': True})
        with self.assertRaises(RuntimeError):
            self.budget.run('extract', 'c', {'urls': ['g']}, lambda: {})

    def test_free_quota_fail_closed(self):
        usage = {'success': True, 'account': {'current_plan': 'Researcher', 'plan_limit': 1000, 'plan_usage': 0}}
        self.assertTrue(self.budget.free_guard(usage)['allowed'])
        usage['account']['plan_usage'] = 995
        self.assertFalse(self.budget.free_guard(usage)['allowed'])
        usage['account']['current_plan'] = 'Pay as you go'
        self.assertFalse(self.budget.free_guard(usage)['allowed'])
        self.assertFalse(self.budget.free_guard({})['allowed'])

    def test_redaction_and_no_raw_text_storage(self):
        with patch.dict(os.environ, {'TAVILY_API_KEY': 'test-secret-value'}):
            safe_save(self.path, {'raw_content': 'UNIQUE_RAW_SENTINEL', 'items': [{'content': 'snippet', 'body_text': 'body'}], 'note': 'test-secret-value'})
        saved = self.path.read_text()
        self.assertNotIn('UNIQUE_RAW_SENTINEL', saved)
        self.assertNotIn('snippet', saved)
        self.assertNotIn('test-secret-value', saved)
        self.assertIn('REDACTED', saved)

    def test_dates_absolute_only(self):
        self.assertEqual(explicit_date('2025-01-15T12:00:00Z'), '2025-01-15')
        self.assertEqual(explicit_date('Wed, 15 Jan 2025 12:00:00 GMT'), '2025-01-15')
        for value in ('yesterday', '2 days ago', '2025-99-99', None):
            self.assertIsNone(explicit_date(value))

    def test_short_complete_and_menu_quality(self):
        short = 'Officials announced a Gaza ceasefire agreement after weeks of negotiations involving several delegations. The agreement includes the release of hostages and prisoners and sets a timetable for the ceasefire to begin.'
        self.assertTrue(text_metrics(short)['quality_pass'])
        self.assertTrue(text_metrics(short)['short_complete_candidate'])
        self.assertFalse(text_metrics('menu cookie privacy policy subscribe\n' * 100)['quality_pass'])
        self.assertFalse(text_metrics('Access denied. ' + short)['quality_pass'])

    def test_permissions_independent_from_technical_success(self):
        c = dict.fromkeys(('domain_match', 'date_verified', 'date_in_range', 'relevance_verified', 'text_quality_pass'), True)
        c.update(article_type='news', processing_permission='unknown', external_api_permission='unknown')
        self.assertTrue(apply_readiness(c)['technical_ready'])
        self.assertFalse(c['analysis_ready'])
        c['processing_permission'] = 'allowed'
        self.assertTrue(apply_readiness(c)['analysis_ready'])
        self.assertFalse(c['external_analysis_ready'])

    def test_blocked_and_sufficient_not_extracted(self):
        media = {'m': {'domain': 'example.com'}}
        base = {'media_id': 'm', 'domain_match': True, 'date_in_range': True, 'relevance_verified': True, 'article_type': 'news'}
        rows = [base | {'url': 'https://example.com/a', 'raw_content_exists': True, 'text_quality_pass': True},
                base | {'url': 'https://example.com/b'}, base | {'url': 'https://example.com/c'},
                base | {'url': 'https://example.com.evil/a'}]
        urls, excluded = plan_extract(rows, ['https://example.com/b'], EvidenceStore(), media)
        self.assertEqual(urls, ['https://example.com/c'])
        self.assertEqual(len(excluded), 3)

    def test_raw_response_reduced_to_metadata(self):
        root = Path(__file__).resolve().parents[1]
        experiment = TavilyCollection.__new__(TavilyCollection)
        experiment.event = EventConfig.model_validate_json((root / 'configs/collection_event.json').read_text())
        experiment.store = EvidenceStore()
        experiment.policy = {'sources': {'m': {}}}
        m = {'media_id': 'm', 'name': 'Media', 'country': 'Country', 'domain': 'example.com'}
        c = experiment.candidate({'url': 'https://example.com/news/story', 'title': 'Gaza ceasefire agreement', 'published_date': '2025-01-15', 'content': 'SNIPPET_SENTINEL', 'raw_content': 'BODY_SENTINEL'}, m)
        self.assertNotIn('BODY_SENTINEL', json.dumps(c))
        self.assertNotIn('SNIPPET_SENTINEL', json.dumps(c))
        self.assertTrue(c['provider_date_in_range'])
        self.assertFalse(c['date_verified'])
        self.assertFalse(c['analysis_ready'])

    def test_basic_search_parameters(self):
        event = EventConfig(event_id='event', event_name='Gaza', start_date='2025-01-15', end_date='2025-01-22', relevance_groups=[['gaza']])
        p = search_parameters(event, {'domain': 'wafa.ps'})
        self.assertFalse(p['auto_parameters'])
        self.assertEqual(p['search_depth'], 'basic')
        self.assertEqual(p['max_results'], 3)
        self.assertFalse(p['include_answer'])

    def test_amp_not_assumed_same_and_no_date_transfer(self):
        store = EvidenceStore()
        self.assertFalse(store.identity('https://example.com/amp/story', 'https://example.com/story', 'example.com')['same_article'])
        self.assertEqual(store.publication('https://example.com/story', {'domain': 'example.com', 'media_id': 'm'})['status'], 'unverified')

    def test_related_link_contamination_and_newsletter(self):
        event = EventConfig(event_id='e', event_name='Gaza ceasefire', start_date='2025-01-15', end_date='2025-01-22', relevance_groups=[['gaza'], ['ceasefire']])
        row = {'title': 'TikTok ban', 'url': 'https://example.com/article', 'article_type': 'news', 'relevance_verified': True}
        self.assertFalse(validate_metadata(row, event)['relevance_verified'])
        row = {'title': 'Gaza ceasefire agreement', 'url': 'https://example.com/newsletters/item', 'article_type': 'news', 'relevance_verified': True}
        self.assertEqual(validate_metadata(row, event)['article_type'], 'newsletter')

    def test_empty_result_pipeline_and_charts(self):
        root = Path(self.tmp.name)
        source_root = Path(__file__).resolve().parents[1]
        for rel in ['configs/media_sources.json', 'configs/collection_event.json', 'configs/collection_policy.json',
                    'data/raw/middle_east/gaza_ceasefire_202501/article_candidates.json', 'outputs/logs/news_collection_gaza_ceasefire_202501.json']:
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((source_root / rel).read_bytes())
        class Fake:
            def usage(self):
                return {'success': True, 'account': {'current_plan': 'Researcher', 'plan_limit': 1000, 'plan_usage': 0}}
            def post_metadata(self, endpoint, payload, consume):
                return consume({'results': []}) | {'success': True, 'http_status': 200, 'usage': {'credits': 1}}
        experiment = TavilyCollection(root, client=Fake())
        experiment.precheck()
        for media in experiment.media:
            experiment.search(media)
        self.assertEqual(experiment.extract()['status'], 'skipped')
        result = experiment.save()
        self.assertEqual(result['search_success_media'], 0)
        self.assertEqual(result['api_connection_success_media'], 5)
        self.assertEqual(result['response_reported_credits'], 5)
        self.assertEqual(len(experiment.charts()), 3)
        import xml.etree.ElementTree as ET
        for p in experiment.charts():
            ET.parse(p)


if __name__ == '__main__':
    unittest.main()
