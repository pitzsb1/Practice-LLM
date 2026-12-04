"""Offline fault injection for the final release."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import requests

from workflows.agent_runner import save
from workflows.automated_news import SharedBudget, update_feed
from workflows.news_agent import NewsAgent
from workflows.korean_briefing import localize


class FinalStabilityTests(TestCase):
    def test_http_failures_are_counted_and_stop_retry(self):
        for status in (401, 403, 429, 500, 503):
            for kind in ('articles', 'details'):
                with self.subTest(status=status, kind=kind):
                    agent=NewsAgent('.', 'live')
                    agent.work['remaining']=2
                    response=requests.Response()
                    response.status_code=status
                    with patch('dotenv.dotenv_values',return_value={'NEWSAPI_AI_KEY':'fixture'}), patch(
                            'requests.post',return_value=response) as post:
                        self.assertEqual(agent.provider(kind,{}),{})
                        self.assertEqual(agent.provider(kind,{}),{})
                    post.assert_called_once()
                    self.assertEqual(agent.budget.counts['newsapi_ai'],1)
                    self.assertEqual(agent.work['provider_errors'][0]['http_status'],status)

    def test_timeout_and_invalid_success_response(self):
        for case in ('timeout','invalid_json','list','empty'):
            with self.subTest(case=case):
                agent=NewsAgent('.', 'live')
                agent.work['remaining']=1
                response=Mock()
                response.json.return_value=[] if case=='list' else {}
                if case=='invalid_json':
                    response.json.side_effect=ValueError('fixture')
                with patch('dotenv.dotenv_values',return_value={'NEWSAPI_AI_KEY':'fixture'}), patch(
                        'requests.post',return_value=response,
                        side_effect=requests.Timeout() if case=='timeout' else None) as post:
                    self.assertEqual(agent.provider('articles',{}),{})
                    self.assertEqual(agent.provider('articles',{}),{})
                post.assert_called_once()
                self.assertEqual(agent.budget.counts['newsapi_ai'],1)
                self.assertTrue(agent.work['provider_errors'])

    def test_exhausted_durable_budget_does_not_call_provider(self):
        with TemporaryDirectory() as temp:
            ledger=Path(temp)/'ledger.json'
            caps={'newsapi_ai':1,'openai':0,'gnews':0,'tavily':0,'http':0}
            SharedBudget(ledger,caps).reserve('newsapi_ai')
            agent=NewsAgent('.', 'live',budget=SharedBudget(ledger,caps))
            agent.work['remaining']=5
            with patch('dotenv.dotenv_values',return_value={'NEWSAPI_AI_KEY':'fixture'}),patch('requests.post') as post:
                self.assertEqual(agent.provider('details',{}),{})
                self.assertEqual(agent.work['provider_errors'][0]['type'],'budget_exhausted')
                post.assert_not_called()
            self.assertEqual(json.loads(ledger.read_text())['newsapi_ai'],1)

    def test_provider_free_quota_stops_body_request(self):
        agent=NewsAgent('.', 'live')
        agent.work['remaining']=0
        with patch('dotenv.dotenv_values',return_value={'NEWSAPI_AI_KEY':'fixture'}),patch('requests.post') as post:
            self.assertEqual(agent.provider('details',{}),{})
            post.assert_not_called()
        self.assertEqual(agent.budget.counts['newsapi_ai'],0)

    def test_save_failure_keeps_previous_feed_and_cleans_temporary_file(self):
        with TemporaryDirectory() as temp:
            feed=Path(temp)/'feed.json'
            save(feed,{'previous':{'generation_level':2}})
            before=feed.read_bytes()
            row={'event_id':'new','run_id':'fixture','generation_level':1,'neutral_brief':'fixture',
                 'execution_mode':'live','publication_status':'validated_local','display_permission':'allowed',
                 'validation':{'rule_validation_passed':True}}
            with patch.object(Path,'replace',side_effect=OSError('simulated disk failure')):
                with self.assertRaises(OSError):
                    update_feed(feed,[row])
            self.assertEqual(feed.read_bytes(),before)
            self.assertEqual(list(feed.parent.iterdir()),[feed])

    def test_replay_synthetic_and_lower_level_cannot_replace_existing(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'feed.json'
            row={'event_id':'same','run_id':'fixture','generation_level':2,'neutral_brief':'fixture',
                 'execution_mode':'live','publication_status':'validated_local','display_permission':'allowed',
                 'validation':{'rule_validation_passed':True}}
            self.assertEqual(update_feed(path,[row])[0]['action'],'added')
            self.assertEqual(update_feed(path,[row])[0]['action'],'unchanged')
            for variant in ({'execution_mode':'replay'},{'execution_mode':'synthetic'},{'generation_level':1},
                            {'validation':{'rule_validation_passed':False}}):
                self.assertEqual(update_feed(path,[row|variant]),[])
            self.assertEqual(json.loads(path.read_text()),{'same':row})

    def test_unapproved_text_is_never_sent_to_model(self):
        client=Mock()
        reserve=Mock()
        self.assertEqual(localize([{'event_id':'fixture','generation_level':1}],{},client,reserve,Mock()),{})
        client.responses.parse.assert_not_called()
        reserve.assert_not_called()
