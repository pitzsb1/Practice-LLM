import hashlib
import unittest
from workflows.multi_source import analysis_priority,article_permissions,can_publish_level2,origin_for,origin_for_statement,reviewed_observation


class MultiSourceTests(unittest.TestCase):
    def setUp(self):
        self.article={'article_id':'a','canonical_url':'https://example.org/news','collection_method':'official_rss',
                      'source_name':'Example','source_country':'Exampleland'}

    def test_metadata_and_unknown_rights_cannot_unlock_external_analysis(self):
        policy={'source_type':'press','official_domain':'example.org','local_processing_allowed':'allowed',
                'external_llm_processing_allowed':'allowed','local_display_allowed':'allowed','derived_output_allowed':'allowed'}
        self.assertTrue(article_permissions(self.article,{'example':policy})['external'])
        self.assertFalse(article_permissions(self.article|{'collection_method':'newsapi_ai'},{'example':policy})['external'])
        self.assertFalse(article_permissions(self.article,{})['external'])

    def test_wire_and_statement_origins_are_not_independent(self):
        for wire in ('Associated Press','Reuters'):
            a=origin_for(self.article,authors=[wire])
            b=origin_for(self.article|{'article_id':'b'},authors=[wire])
            self.assertEqual(a['origin_id'],b['origin_id'])
            self.assertFalse(a['independent_origin_confirmed'])
        a=origin_for_statement(self.article,"Netanyahu's office said both leaders met.")
        b=origin_for_statement(self.article|{'article_id':'b'},"Netanyahu's office said both leaders met.")
        self.assertEqual(a['origin_id'],b['origin_id'])
        self.assertFalse(a['independent_origin_confirmed'])

    def test_level_two_gate_does_not_count_outlets(self):
        record={'verification_status':'CORROBORATED','confirmed_independent_origin_count':1,'supporting_article_count':3}
        self.assertFalse(can_publish_level2(True,[record],True,True))
        record['confirmed_independent_origin_count']=2
        self.assertTrue(can_publish_level2(True,[record],True,True))
        self.assertFalse(can_publish_level2(False,[record],True,True))

    def test_analysis_priority_counts_outlet_countries_separately(self):
        by_id={'a':self.article,'b':self.article|{'source_name':'Another','source_country':'Anotherland'}}
        self.assertEqual(analysis_priority({'article_ids':['a','b']},by_id,{}),(0,2,2,2))

    def test_independent_origin_review_is_bound_to_document_and_span(self):
        span='A reporter observed the event directly.'
        proof={'review_status':'confirmed','basis':'original_field_reporting',
               'source_url':self.article['canonical_url'],'origin_id':'newsroom:one',
               'span_sha256':hashlib.sha256(span.encode()).hexdigest()}
        self.assertTrue(reviewed_observation(self.article,span,proof)['independent_origin_confirmed'])
        self.assertIsNone(reviewed_observation(self.article,span+' More text.',proof))
        self.assertIsNone(reviewed_observation(self.article,span,proof|{'origin_id':'speaker:office'}))
