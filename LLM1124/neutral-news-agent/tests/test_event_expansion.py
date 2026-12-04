"""Offline synthetic fixtures, never injected into collected news artifacts."""
import json,tempfile,unittest
from pathlib import Path
from datetime import timedelta
import numpy as np
from test_latest_news_collection import article
from agents.event_clustering import make_events
from agents.event_expansion import ExpansionBudget,event_query,identity_check,prioritize_events
from agents.event_discovery_v2 import DiscoveryV2


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.budget=ExpansionBudget(Path(self.tmp.name)/'ledger.json')

    def test_search_ten_attempts_and_no_retry(self):
        for i in range(10):self.budget.run('search',str(i),{},lambda:{'success':False})
        self.assertEqual(self.budget.run('search','0',{},lambda:self.fail('retry'))['status'],'failed')
        with self.assertRaises(RuntimeError):self.budget.run('search','extra',{},lambda:{})

    def test_other_api_limits(self):
        for kind,n in [('extract',2),('openai_web_search',3)]:
            for i in range(n):self.budget.run(kind,str(i),{},lambda:{'success':True})
            with self.assertRaises(RuntimeError):self.budget.run(kind,'over',{},lambda:{})

    def test_reserved_interrupted_attempt_not_retried(self):
        with self.assertRaises(RuntimeError):self.budget.run('search','x',{},lambda:(_ for _ in ()).throw(RuntimeError('interrupted')))
        self.assertEqual(self.budget.run('search','x',{},lambda:self.fail('retry'))['status'],'started')

    def test_changed_parameters_rejected(self):
        self.budget.run('search','x',{},lambda:{'success':True})
        with self.assertRaises(ValueError):self.budget.run('search','x',{'query':'new'},lambda:{})

    def test_query_observed_event_only(self):
        a=article(title='Pakistan sends troops to Saudi Arabia')
        event=make_events([a],[0],np.eye(1),'test')[0]
        q=event_query(event,[a]);self.assertIn(a.title,q['query']);self.assertIn('pakistan',q['actors'])
        with self.assertRaises(ValueError):event_query(event,[])

    def test_title_paraphrase_same_action(self):
        a=article(title='Pakistan to send troops to Saudi Arabia after Houthi attacks')
        b=article(article_id='b',title='Pakistan deploys forces to Saudi Arabia')
        self.assertTrue(identity_check(a,b,.92)['same_event_candidate'])

    def test_topic_similarity_not_event_identity(self):
        a=article(title='Israeli airstrike kills people in Gaza')
        b=article(article_id='b',title='Israeli airstrike kills people in Gaza')
        self.assertFalse(identity_check(a,b,.99)['same_event_candidate'])

    def test_city_conflict(self):
        a=article(title='Israeli airstrike in Rafah')
        b=article(article_id='b',title='Israeli airstrike in Khan Younis')
        self.assertFalse(identity_check(a,b,.95)['same_event_candidate'])

    def test_verified_date_required(self):
        a=article(title='Pakistan sends troops to Saudi Arabia')
        b=article(article_id='b',title=a.title,date_verified=False)
        self.assertFalse(identity_check(a,b,.99)['same_event_candidate'])

    def test_time_windows(self):
        a=article(title='Pakistan sends troops to Saudi Arabia')
        b=article(article_id='b',title=a.title,published_at=a.published_at+timedelta(hours=50))
        self.assertFalse(identity_check(a,b,.99,48)['same_event_candidate'])
        self.assertTrue(identity_check(a,b,.99,72)['same_event_candidate'])

    def test_official_statement_does_not_raise_media_tier(self):
        a=article(title='Pakistan sends troops to Saudi Arabia')
        b=article(article_id='b',source_id='second',source_country='Second',title=a.title)
        official=article(article_id='o',source_id='ministry',source_country='Third',source_type='official_statement',title=a.title)
        run=DiscoveryV2.__new__(DiscoveryV2);run.clean=[a,b];run.articles=[a,b];run.out=Path(self.tmp.name)
        run.events=make_events([a,b],[0,0],np.array([[1,.9],[.9,1]]),'test')
        run.expansion_records=[{'accepted':True,'event_id':run.events[0].event_id,'article':official.model_dump(mode='json')}]
        run.apply_expansion()
        self.assertEqual(run.events[0].tier,'B');self.assertEqual(run.events[0].country_count,2)
        self.assertEqual(len(run.official_statements),1);self.assertEqual(len(run.clean),2)

    def test_v1_guard_preserved_when_varying_time_only(self):
        a=article(title='Pakistan sends troops to Saudi Arabia')
        b=article(article_id='b',title=a.title,published_at=a.published_at+timedelta(hours=50))
        run=DiscoveryV2.__new__(DiscoveryV2);run.clean=[a,b];run.semantic=np.array([[1,.99],[.99,1]]);run.lexical=run.semantic.copy()
        self.assertEqual(run.matrix('minilm_v1',24)[0,1],0)
        self.assertGreater(run.matrix('minilm_v1',72)[0,1],.9)
