import unittest
from datetime import timedelta
import numpy as np
from test_latest_news_collection import article
from agents.event_clustering import normalize_title,pair_evidence,cluster_labels,make_events


class EventClusteringTests(unittest.TestCase):
    def test_region_keyword_alone_insufficient(self):
        a=article(title='Gaza aid needs grow')
        b=article(article_id='b',title='Gaza hospital system under strain')
        self.assertFalse(pair_evidence(a,b,.8)['eligible'])

    def test_actor_action_date_agreement(self):
        a=article(title='Pakistan to send troops to Saudi Arabia after Houthi attacks')
        b=article(article_id='b',title='Pakistan deploy troops to Saudi Arabia for defense')
        self.assertTrue(pair_evidence(a,b,.9)['eligible'])

    def test_different_city_strikes_separate(self):
        a=article(title='Israeli airstrike kills three in Rafah')
        b=article(article_id='b',title='Israeli airstrike kills three in Khan Younis')
        self.assertFalse(pair_evidence(a,b,.95)['eligible'])

    def test_temporal_separation(self):
        a=article(title='Pakistan send troops to Saudi Arabia')
        b=article(article_id='b',title=a.title,published_at=a.published_at+timedelta(days=5))
        self.assertFalse(pair_evidence(a,b,.99)['eligible'])

    def test_different_action_separate(self):
        a=article(title='Israeli airstrike in Gaza')
        b=article(article_id='b',title='Israeli election in Gaza')
        self.assertFalse(pair_evidence(a,b,.9)['eligible'])

    def test_complete_linkage_no_chain_merge(self):
        scores=np.array([[1,.9,.2],[.9,1,.9],[.2,.9,1]])
        self.assertEqual(len(set(cluster_labels(scores,.8))),2)

    def test_unknown_independence_and_singleton(self):
        a=article();event=make_events([a],np.array([0]),np.eye(1),'test')[0]
        self.assertIsNone(event.independent_source_count)
        self.assertEqual(event.clustering_confidence,'unclassified_singleton')
        self.assertFalse(event.analysis_ready)

    def test_unicode_normalization(self):
        self.assertEqual(normalize_title('ＧＡＺＡ — Ceasefire!'),'gaza ceasefire')
