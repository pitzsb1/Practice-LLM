"""Synthetic unit fixtures; never written to real collected evidence outputs."""
from pathlib import Path
import tempfile,unittest
from test_latest_news_collection import article
from schemas.framing_evidence import FramingEvidenceItem
from schemas.framing_analysis import FramingObservation
from schemas.factual_evidence import FactualEvidence,FactualExtraction
from tools.framing_evidence_collector import from_cached_article,item,deduplicate_items,evidence_level,extract_head_fields,extract_body_fields
from tools.factual_evidence_collector import Phase06Budget,can_send_external,FactualEvidenceCollector
from tools.reliefweb_client import ReliefWebClient,reports_payload
from agents.headline_framing_analysis import analyze_local,analyze_with_llm,validate_analysis
from agents.factual_evidence_analysis import extract_factual,validate_factual
from agents.evidence_readiness import readiness
from tools.evidence_safety import sanitize

def framing(**kwargs):return from_cached_article(article(**kwargs),'e',True)
def factual(**kwargs):
    base=dict(evidence_id='b',event_id='e',source_name='Synthetic Ministry',source_type='Government Statement',original_publisher='Synthetic Ministry',
        document_title='Synthetic report',document_url='https://example.com/a',collected_at='2026-11-30T00:00:00Z')
    return FactualEvidence(**(base|kwargs))

class DualTrackTests(unittest.TestCase):
    def test_url_redactor_does_not_corrupt_risk_slug(self):
        url='https://example.com/at-risk-losing-power-netanyahu-unity-government'
        self.assertEqual(sanitize(url),url)
        self.assertEqual(sanitize('sk-abcdefghijklmnop123456'), '[REDACTED]')
    def test_provided_metadata_permission_is_explicit(self):
        f=from_cached_article(article(),'e',False)
        self.assertEqual(f.evidence_scope,'skipped');self.assertEqual(analyze_local(f).analysis_status,'skipped')

    def test_headline_only_and_full_scope_gate(self):
        f=framing();self.assertEqual(f.evidence_scope,'A1')
        with self.assertRaises(ValueError):type(f).model_validate(f.model_dump()|{'evidence_scope':'A3'})

    def test_rss_supplement_requires_actual_different_text(self):
        f=framing(description='Actual authorized different RSS text.',storage_permission='allowed')
        self.assertEqual(f.evidence_scope,'A2')
        f=framing(description=article().title,storage_permission='allowed')
        self.assertEqual(len(f.evidence_items),1);self.assertEqual(f.evidence_scope,'A1')

    def test_search_summary_not_rss_or_lead(self):
        f=framing();f.evidence_items.append(item(f.article_id,'search_summary','Invented service commentary',f.canonical_url,'search_service','test_fixture'))
        self.assertEqual(evidence_level(f.evidence_items),'A1')
        self.assertFalse(any(o.evidence_text=='Invented service commentary'for o in analyze_local(f).observations))

    def test_og_description_is_not_article_subtitle(self):
        head=b'<head><title>Same title</title><meta property="og:title" content="Same title"/><meta property="og:description" content="Description only"/><script type="application/ld+json">{"headline":"Same title","description":"Description only"}</script></head>'
        policy={'metadata_processing_permission':'allowed','metadata_storage_permission':'allowed'}
        rows=extract_head_fields(head,'a','https://example.com/a',policy)
        self.assertEqual(len(rows),2);self.assertTrue(any(r.text_type=='og_description'for r in rows))
        self.assertFalse(any(r.text_type in('subheadline','lead_paragraph')for r in rows))
        self.assertEqual(extract_head_fields(head,'a','https://example.com/a',{}),[])

    def test_subtitle_section_and_lead_selectors(self):
        data=b'<div><p class="sub">Subtitle</p><h2>Heading</h2><p class="lead">Lead</p></div>'
        p={'body_processing_permission':'allowed','body_storage_permission':'allowed','subtitle_xpath':'//p[@class="sub"]','section_xpath':'//h2','lead_xpath':'//p[@class="lead"]'}
        rows=extract_body_fields(data,'a','https://example.com/a',p)
        self.assertEqual({r.text_type for r in rows},{'subheadline','section_heading','lead_paragraph'})
        self.assertEqual(extract_body_fields(data,'a','https://example.com/a',{}),[])

    def test_unknown_item_permission_rejected(self):
        with self.assertRaises(ValueError):FramingEvidenceItem(evidence_id='x',text_type='headline',text='Text',source_url='https://example.com/a',extraction_method='test',permission_basis='unknown')

    def test_planned_is_not_verified_completed(self):
        a=analyze_local(framing(title='Pakistan to send troops to Saudi Arabia'))
        self.assertIn('planned',a.action_status);self.assertFalse(a.full_article_analysis)
        self.assertIn('Security / Military',a.framing_types)

    def test_present_headline_ambiguous(self):
        self.assertIn('unresolved',analyze_local(framing(title='Pakistan sends troops to Saudi Arabia')).action_status)

    def test_absent_claim_and_scope_violations_detected(self):
        f=framing(title='Pakistan to send troops to Saudi Arabia');a=analyze_local(f)
        a.observations.append(FramingObservation(category='core_action',statement='The deployment completed.',interpretation='completed',evidence_id=f.evidence_items[0].evidence_id,evidence_text='The deployment completed.',rule_id='core_action'))
        self.assertFalse(validate_analysis(a,f)[-1]['detector_supported'])
        a.full_article_analysis=True;self.assertTrue(all(not r['scope_valid']for r in validate_analysis(a,f)))

    def test_quote_location_not_entailment(self):
        f=framing(title='Pakistan to send troops to Saudi Arabia');a=analyze_local(f);rows=validate_analysis(a,f)
        self.assertTrue(all(r['quote_located']for r in rows));self.assertTrue(all('not_proved'in r['semantic_support']for r in rows))

    def test_external_permission_blocks_llm(self):
        f=framing()
        with self.assertRaises(ValueError):analyze_with_llm(f,None,None,True)
        with self.assertRaises(ValueError):analyze_with_llm(f,None,None,False)
        self.assertFalse(can_send_external(f.evidence_items))

    def test_factual_text_unknown_permissions_rejected(self):
        with self.assertRaises(ValueError):factual(evidence_text='Content')

    def test_official_contents_are_attributed_not_verified(self):
        e=factual(evidence_text='The ministry announced a plan.',processing_permission='allowed',storage_permission='allowed',relevance_status='event_related_content_confirmed')
        result=extract_factual('e',[e]);self.assertEqual(len(result.attributed_claims),1);self.assertFalse(result.fact_candidates)
        self.assertEqual(result.attributed_claims[0].attributed_to,e.original_publisher);self.assertFalse(result.attributed_claims[0].verified_fact)

    def test_unrelated_report_not_forced_into_event(self):
        e=factual(evidence_text='Unrelated humanitarian situation.',processing_permission='allowed',storage_permission='allowed',relevance_status='unrelated')
        self.assertEqual(extract_factual('e',[e]).status,'insufficient_evidence')

    def test_metadata_is_not_factual_content(self):
        e=factual();result=extract_factual('e',[e]);self.assertFalse(result.fact_candidates);self.assertEqual(result.status,'insufficient_evidence')

    def test_factual_unsupported_statement_detected(self):
        e=factual(evidence_text='The ministry announced a plan.',processing_permission='allowed',storage_permission='allowed',relevance_status='event_related_content_confirmed')
        result=extract_factual('e',[e]);result.attributed_claims[0].statement='The deployment was completed.'
        self.assertFalse(validate_factual(result,[e])[0]['detector_supported'])

    def test_same_wire_origin_not_two_independent_evidence(self):
        e=factual(evidence_text='A sourced sentence.',processing_permission='allowed',storage_permission='allowed',relevance_status='event_related_content_confirmed',
            source_type='Wire Service Report',origin_group='AP',independence_status='confirmed_independent_origin')
        second=e.model_copy(update={'evidence_id':'b2','source_name':'Reprint'})
        r=readiness('e',[],[],[e,second],extract_factual('e',[e,second]))
        self.assertEqual(r['confirmed_independent_origins'],1);self.assertFalse(r['cross_verification_ready'])

    def test_headline_ready_does_not_unlock_neutral_summary(self):
        f=framing();a=analyze_local(f);r=readiness('e',[f],[a],[],FactualExtraction(event_id='e'))
        self.assertTrue(r['headline_analysis_ready']);self.assertFalse(r['neutral_brief_ready']);self.assertFalse(r['detailed_neutral_summary_ready'])

    def test_phase_api_limits(self):
        with tempfile.TemporaryDirectory()as d:
            b=Phase06Budget(Path(d)/'ledger.json')
            for kind,limit in b.LIMITS.items():
                for i in range(limit):b.run(kind,str(i),{},lambda:{'success':True})
                with self.assertRaises(RuntimeError):b.run(kind,'over',{},lambda:{})

    def test_reliefweb_no_unapproved_appname_call(self):
        self.assertEqual(ReliefWebClient().search({},None,None)['api_calls'],0)
        self.assertFalse(ReliefWebClient('arbitrary',False,True).enabled)
        p=reports_payload('synthetic query','2026-11-27','2026-11-30','pak')
        self.assertEqual(p['filter']['conditions'][0]['field'],'date.original');self.assertNotIn('body',p['fields']['include'])

    def test_unknown_body_permission_does_not_fetch(self):
        with tempfile.TemporaryDirectory()as d:
            collector=FactualEvidenceCollector(Path(d),Path(d),[{'domain':'example.com'}])
            e=factual();self.assertEqual(collector.acquire_authorized_contents([e],[]),[e])
