from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tools.official_source_retriever import OfficialRetriever, query_for, registry, same_event
from workflows.automated_news import SharedBudget, update_feed, verify_attribution

ROOT = Path(__file__).resolve().parents[1]


class AutomatedNewsTests(TestCase):
    def test_source_policies_remain_explicit(self):
        rows = registry(ROOT)
        self.assertEqual(rows['ocha']['derived_output_allowed'], 'prohibited')
        self.assertEqual(rows['unifil']['external_llm_processing_allowed'], 'unknown')
        self.assertEqual(rows['govuk']['external_llm_processing_allowed'], 'allowed')

    def test_identity_requires_more_than_geography(self):
        date = datetime(2026, 11, 30, tzinfo=timezone.utc)
        title = 'UK announces emergency winter shelter relief for Gaza'
        self.assertFalse(same_event(title, date.date(), {'title':'Gaza market reopens', 'date':date}))
        self.assertTrue(same_event(title, date.date(), {'title':title, 'date':date}))
        self.assertNotEqual(query_for(title, date, 0), query_for(title, date, 1))

    def test_official_candidate_rejects_non_release_or_stale_publication(self):
        client = OfficialRetriever(registry(ROOT), datetime(2026, 11, 30, tzinfo=timezone.utc))
        row = {'link':'/government/news/title','format':'press_release','title':'Gaza aid update',
               'public_timestamp':'2026-11-28T00:00:00Z'}
        self.assertEqual(client.gov_candidate(row)['source_id'], 'govuk')
        self.assertIsNone(client.gov_candidate(row | {'format':'travel_advice'}))
        self.assertIsNone(client.gov_candidate(row | {'public_timestamp':'2026-11-19T00:00:00Z'}))

    def test_persistent_budget_counts_failed_reservations(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)/'budget.json'
            SharedBudget(path).reserve('gnews')
            budget = SharedBudget(path)
            budget.reserve('gnews')
            with self.assertRaises(RuntimeError):
                budget.reserve('gnews')
            with self.assertRaises(RuntimeError):
                budget.reserve('tavily')

    def test_feed_merge_deduplicates_preserves_and_rejects(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)/'feed.json'
            article = {'event_id':'event','run_id':'r1','generation_level':1,'neutral_brief':'first',
                       'display_permission':'allowed','execution_mode':'live',
                       'publication_status':'validated_local','validation':{'rule_validation_passed':True}}
            self.assertEqual(update_feed(path,[article])[0]['action'],'added')
            self.assertEqual(update_feed(path,[article | {'run_id':'r2'}])[0]['action'],'unchanged')
            snapshot = path.read_bytes()
            self.assertEqual(update_feed(path,[article | {'execution_mode':'synthetic'}]),[])
            self.assertEqual(update_feed(path,[article | {'validation':{}}]),[])
            self.assertEqual(path.read_bytes(),snapshot)
            self.assertEqual(update_feed(path,[article | {'neutral_brief':'revised'}])[0]['action'],'updated')

    def test_official_publication_cannot_count_as_independent_corroboration(self):
        card = {'event_id':'event','evidence_id':'lead','source_name':'Publisher',
                'content_scope':'press_release_lead','source_url':'https://example.com/one',
                'source_origin_id':'government','_lead':'The ministry announced a plan.'}
        result = verify_attribution(card)
        self.assertEqual(result.verification_status, 'ATTRIBUTED_CLAIM')
        self.assertEqual(result.confirmed_independent_origin_count, 0)
        self.assertEqual(result.evidence_ids, ['lead'])

    def test_update_news_only_once_per_click(self):
        result = {'summary': {'execution_status':'completed','discovered_events':1}}
        with patch('dashboard.lab.update_news',return_value=result) as execute:
            app = AppTest.from_file(str(ROOT/'app.py')).run()
            execute.assert_not_called()
            next(btn for btn in app.button if btn.label=='UPDATE NEWS').click().run()
            app.run()
            self.assertFalse(app.exception)
            execute.assert_called_once()
