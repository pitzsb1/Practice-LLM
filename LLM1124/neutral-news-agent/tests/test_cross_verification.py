"""Synthetic verification boundaries; not real-world factuality accuracy labels."""
import unittest
from agents.statement_verification import normalize_inputs,facets,hydrate,evaluate,make_clusters,classify,explicit_attribution,search_decision
from schemas.cross_verification import EvidenceRelation

PARENT={'statement_id':'synthetic_parent','event_id':'synthetic_event','statement_type':'fact_candidate','article_id':'synthetic_article','proposition_key':'Eisenkot,Netanyahu|meeting,coalition_proposal|past_tense_report_not_verified_execution','evidence_scope':'synthetic','evidence_id':'synthetic_evidence','evidence_locator':{'sentence_index':0},'attributed_to':None}
TEXT='Netanyahu and Eisenkot met Sunday to form a unity government.'

def relation(statement,origin='wire:AP',independent=False,kind='supports'):
    return EvidenceRelation(statement_id=statement.statement_id,article_id='a'+origin,evidence_id='e'+origin,source_url='https://example.com/synthetic',origin_id=origin,origin_identity_confirmed=True,independent_origin_confirmed=independent,relation=kind,semantic_support_status='synthetic',retrieval_similarity=.99,tfidf_similarity=.99,checks={},sentence_index=0,start_char=0,end_char=60,context_sentence_indices=[0],reason='synthetic_tuple_test',context_reviewed=True,source_metadata_verified=True)

class CrossVerificationTests(unittest.TestCase):
    def statement(self):return hydrate(normalize_inputs([PARENT])[0],TEXT,'synthetic_version')
    def test_atomic_split_preserves_parent_and_does_not_guess_negation(self):
        rows=normalize_inputs([PARENT]);self.assertEqual(len(rows),2);self.assertTrue(all(s.parent_statement_id=='synthetic_parent' and s.negation is None and s.subject is None for s in rows))
    def test_purpose_clause_does_not_turn_completed_meeting_into_plan(self):
        self.assertEqual(facets(TEXT,'meeting')['modality'],'reported_past')
    def test_explicit_meeting_tuple_support(self):
        self.assertEqual(evaluate(self.statement(),TEXT)[0],'supports')
    def test_proposed_and_completed_actions_not_equivalent(self):
        self.assertNotEqual(evaluate(self.statement(),'Netanyahu and Eisenkot will meet Sunday.')[0],'supports')
    def test_explicit_action_negation_can_contradict_same_bound_tuple(self):
        self.assertEqual(evaluate(self.statement(),'Netanyahu and Eisenkot did not meet Sunday.')[0],'contradicts')
    def test_different_time_is_not_automatically_contradiction(self):
        self.assertEqual(evaluate(self.statement(),'Netanyahu and Eisenkot met Monday.')[0],'partially_supports')
    def test_republication_not_multiple_independent_origins(self):
        s=self.statement();r=classify(s,[relation(s),relation(s)])
        self.assertEqual(r.verification_status,'SINGLE_SOURCE_SUPPORTED');self.assertEqual(r.supporting_origin_count,1);self.assertEqual(r.confirmed_independent_origin_count,0)
    def test_corroboration_requires_confirmed_independent_origins(self):
        s=self.statement();self.assertNotEqual(classify(s,[relation(s,'A'),relation(s,'B')]).verification_status,'CORROBORATED')
        self.assertEqual(classify(s,[relation(s,'A',True),relation(s,'B',True)]).verification_status,'CORROBORATED')
    def test_missing_evidence_is_insufficient_not_unsupported(self):
        self.assertEqual(classify(self.statement(),[]).verification_status,'INSUFFICIENT_EVIDENCE')
    def test_speaker_office_is_not_guessed_as_person(self):
        a=explicit_attribution("Netanyahu's office said the talks continued.");self.assertEqual(a['subject'],"Netanyahu's office");self.assertIsNone(explicit_attribution('He said the talks continued.')['subject'])
    def test_unknown_roles_not_merged_by_similar_words(self):
        rows=normalize_inputs([PARENT,PARENT|{'statement_id':'synthetic_other'}]);self.assertEqual(len(make_clusters(rows)),4)
    def test_adjacent_uncertainty_prevents_definitive_rule_support(self):
        self.assertEqual(evaluate(self.statement(),TEXT,['The meeting was not confirmed by the officials.'])[0],'uncertain')
    def test_unverified_metadata_or_context_cannot_support_final_status(self):
        s=self.statement();e=relation(s);e.source_metadata_verified=False
        self.assertEqual(classify(s,[e]).verification_status,'INSUFFICIENT_EVIDENCE')
        e.source_metadata_verified=True;e.context_reviewed=False
        self.assertEqual(classify(s,[e]).verification_status,'INSUFFICIENT_EVIDENCE')
    def test_context_name_not_guessed_as_pronoun_speaker(self):
        self.assertIsNone(explicit_attribution('He said the talks had continued.',"Netanyahu's office released a statement.")['subject'])
    def test_search_stops_after_two_rounds(self):
        r=classify(self.statement(),[]);self.assertTrue(search_decision([r],0)['should_search']);self.assertFalse(search_decision([r],2)['should_search'])

if __name__=='__main__':unittest.main()
