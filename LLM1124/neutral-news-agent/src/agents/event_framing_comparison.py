"""Compare located rule outputs, without turning repeated text into verified facts."""
from collections import defaultdict


def compare_event(event,analyses,independence):
    records=[a for a in analyses if a.event_id==event['event_id'] and a.analysis_engine!='C_restricted'];origin={x['article_id']:x for x in independence};grouped=defaultdict(list)
    for a in records:
        for s in a.statements:grouped[s.proposition_key].append(s)
    common=[];specific=[]
    for key,values in grouped.items():
        ids=sorted({v.article_id for v in values});media={a.source_name for a in records if a.article_id in ids}
        item={'proposition_key':key,'statement_ids':[v.statement_id for v in values],'article_ids':ids,'media_count':len(media),'dependence_units':sorted({origin.get(i,{}).get('dependence_group','unknown:'+i) for i in ids}),'independently_verified':False,'support_status':'shared_actor_action_temporal_rule_pattern_not_verified_same_proposition'}
        (common if len(media)>=2 else specific).append(item)
    frames=[{'article_id':a.article_id,'source':a.source_name,'country':a.source_country,'framing_types':a.framing_types,'signal_counts':a.frame_signal_counts,'main_actors':a.main_actors,'quotation_subjects':a.quotation_subjects,'emphasis':a.emphasis,'scope':a.analysis_scope} for a in records]
    return {'event_id':event['event_id'],'event_title':event['representative_title'],'article_count':len(records),'media_count':len({a.source_name for a in records}),'country_count':len({a.source_country for a in records if a.source_country}),'independent_source_count':None,'common_information_candidates':common,'media_specific_information':specific,'framing_differences':frames,'attributed_claims':[s.model_dump() for a in records for s in a.statements if s.statement_type=='claim'],'conflicting_claim_candidates':[],'conflict_detection_status':'No semantically validated opposing propositions. No contradiction fabricated from keyword/tense differences.','uncertainty':['Shared rule patterns may represent different propositions or time references.','Syndicated copies do not provide independent corroboration.'],'evidence_links':[{'article_id':a.article_id,'url':a.source_url,'evidence_ids':[e.evidence_id for e in a.evidence]} for a in records],'analysis_scope':'private_local_pipeline_evaluation_of_available_API_text_not_full_article_or_publication_clearance','analysis_engine':sorted({a.analysis_engine for a in records}),'limitations':['Country is publisher metadata, not the viewpoint of the population.','Frame labels are lexical signals, not bias judgments. Missing signals in partial text do not prove editorial omission.','Common-information entries are coarse actor/action rule-pattern candidates, not verified shared facts.','Conflicting-claim detection is restricted to manual review; no model invented labels or evidence quotes saved.']}
