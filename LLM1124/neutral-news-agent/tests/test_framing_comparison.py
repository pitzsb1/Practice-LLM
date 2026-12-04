"""Synthetic boundary tests; never substitute for real article analysis."""
import unittest
from unittest.mock import Mock
from agents.content_framing_analysis import route_engine,attributed,analyze_local,analyze_openai
from agents.event_framing_comparison import compare_event

class FramingComparisonTests(unittest.TestCase):
    def setUp(self):
        self.meta={'article_id':'synthetic_a','media_name':'Synthetic publisher','source_country':'Synthetic country','title':'Netanyahu and Eisenkot meet','url':'https://example.com/synthetic'}
        self.event={'event_id':'synthetic_event','representative_title':'Synthetic meeting candidate'}
        self.policy={'temporary_processing_permission':'conditional','private_evaluation_conditions_satisfied':True,'raw_storage_permission':'unknown','external_api_permission':'unknown'}
    def test_local_processing_independent_of_raw_storage(self):
        self.assertEqual(route_engine(self.policy,True),'B_local_rules')
    def test_unknown_and_unsatisfied_conditions_are_not_allowed(self):
        self.assertEqual(route_engine(self.policy|{'private_evaluation_conditions_satisfied':False},True),'C_restricted')
        self.assertEqual(route_engine(self.policy|{'temporary_processing_permission':'unknown'},True),'C_restricted')
    def test_external_unknown_never_calls_client(self):
        client=Mock();reserve=Mock()
        with self.assertRaises(ValueError):analyze_openai(self.meta,'synthetic text',self.event,self.policy,client,reserve)
        client.with_options.assert_not_called();reserve.assert_not_called()
    def test_unresolved_pronoun_not_fabricated_subject(self):
        self.assertIsNone(attributed('He said they might discuss the proposal.'))
        self.assertEqual(attributed('Netanyahu said the talks could continue.'),'Netanyahu')
    def test_source_sentences_not_persisted_as_statements(self):
        text='Netanyahu said he met Eisenkot after the earlier election, but no agreement was reached.'
        result=analyze_local(self.meta,text,self.event,self.policy,'2026-11-30T00:00:00+00:00')
        self.assertTrue(result.statements);self.assertNotIn(text,result.model_dump_json())
        self.assertTrue(all(p.span_located for p in result.evidence))
        self.assertTrue(all(s.evidence_support_status!='verified' for s in result.statements))
    def test_repetition_is_not_verified_common_fact(self):
        text='Netanyahu met Eisenkot to discuss a possible unity government after the recent election.'
        a=analyze_local(self.meta,text,self.event,self.policy,'2026-11-30T00:00:00+00:00')
        b=analyze_local(self.meta|{'article_id':'synthetic_b','media_name':'Synthetic B'},text,self.event,self.policy,'2026-11-30T00:00:00+00:00')
        result=compare_event(self.event,[a,b],[])
        self.assertTrue(result['common_information_candidates'])
        self.assertTrue(all(not x['independently_verified'] for x in result['common_information_candidates']))
        self.assertIsNone(result['independent_source_count']);self.assertEqual(result['conflicting_claim_candidates'],[])
    def test_duplicate_copy_does_not_become_second_wire_evidence_unit(self):
        import numpy as np
        from tools.content_independence import analyze_independence
        class FakeModel:
            def encode(self,chunks,**kwargs):return np.array([[1.,0.] for _ in chunks])
        text='Netanyahu met Eisenkot to discuss a unity government after the election. The meeting ended without a signed agreement.'
        items=[{'meta':self.meta,'text':text,'authors':['Associated Press']},
               {'meta':self.meta|{'article_id':'synthetic_copy'},'text':text,'authors':[]},
               {'meta':self.meta|{'article_id':'synthetic_wire_other'},'text':'A different synthetic report describes the minister and the coalition negotiations in another place. The proposal was not enacted.','authors':['Associated Press']}]
        results,_,_,_=analyze_independence(items,FakeModel())
        self.assertEqual(len({x['dependence_group'] for x in results}),1)
        self.assertEqual(results[1]['independence_status'],'probable_duplicate')
        self.assertFalse(any(x['independent_reporting_confirmed'] for x in results))
    def test_no_quality_means_restricted_even_with_external_permission(self):
        self.assertEqual(route_engine(self.policy|{'external_api_permission':'allowed'},False),'C_restricted')

if __name__=='__main__':unittest.main()
