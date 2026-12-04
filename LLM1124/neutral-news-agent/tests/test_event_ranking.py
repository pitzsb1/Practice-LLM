import unittest
import numpy as np
from datetime import datetime,timezone
from test_latest_news_collection import article
from agents.event_clustering import make_events
from agents.event_ranking import rank_events,select_top_events


class RankingTests(unittest.TestCase):
    def test_known_same_wire_counted_once(self):
        a=article(wire_service='Reuters')
        b=article(article_id='b',source_id='other',source_country='Other Country',wire_service='Reuters')
        events=make_events([a,b],[0,0],np.array([[1,.9],[.9,1]]),'test')
        ranks=rank_events(events,[a,b],datetime(2026,11,30,tzinfo=timezone.utc))
        self.assertEqual(ranks.iloc[0].distinct_metadata_origin_units,1)
        self.assertIsNone(events[0].independent_source_count)

    def test_score_normalization_and_evidence_separate(self):
        a=article();b=article(article_id='b',source_id='t',source_country='Other')
        events=make_events([a,b],[0,0],np.array([[1,.9],[.9,1]]),'test')
        ranks=rank_events(events,[a,b],datetime(2026,11,30,tzinfo=timezone.utc))
        self.assertTrue(0<=ranks.iloc[0].ranking_score<=1)
        self.assertFalse(ranks.iloc[0].analysis_eligible)
        self.assertEqual(len(select_top_events(ranks)),1)

    def test_tier_c_not_in_cross_country_top(self):
        a=article();events=make_events([a],[0],np.eye(1),'test')
        ranks=rank_events(events,[a],datetime(2026,11,30,tzinfo=timezone.utc))
        self.assertEqual(select_top_events(ranks),[])
