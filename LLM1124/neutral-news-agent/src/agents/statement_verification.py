"""Conservative actor/action tuple checks, not NLI or a fact-truth probability."""
import re,hashlib
from collections import defaultdict
from schemas.cross_verification import NormalizedStatement,VerificationResult
from agents.content_framing_analysis import attributed

ACTION_PATTERNS={'meeting':r'\b(?:met|meet|meeting)\b','coalition_proposal':r'\b(?:form(?:ing|ed)?|discuss(?:ed|ing)?|propos\w*)\b.{0,90}\b(?:unity government|coalition|government)\b','deployment':r'\b(?:deploy\w*|send troops|sent troops|sending troops)\b','attack':r'\b(?:attack\w*|airstrike\w*|bombing|missile strike)\b','ceasefire':r'\b(?:ceasefire|truce)\b','denial':r'\b(?:denied|denies|rejected|rejects|refused)\b'}
PEOPLE={'Netanyahu':r'\b(?:Benjamin\s+)?Netanyahu\b','Eisenkot':r'\b(?:Gadi\s+)?Ei[sz]enkot\b','Trump':r'\b(?:Donald\s+)?Trump\b'}
PLACES=['Jerusalem','Tel Aviv','Gaza','West Bank','Israel','Beirut','Tehran','Saudi Arabia']


def normalize_inputs(statements):
    rows=[]
    for parent in statements:
        parts=parent['proposition_key'].split('|');actors=parts[0].split(',');actions=parts[1].split(',');temporal=parts[2]
        for i,action in enumerate(actions):
            rows.append(NormalizedStatement(statement_id=parent['statement_id']+':atomic:'+str(i),parent_statement_id=parent['statement_id'],event_id=parent['event_id'],statement_type=parent['statement_type'],subject_candidates=actors,action=action,modality=temporal,attribution=parent.get('attributed_to'),source_article_ids=[parent['article_id']],evidence_scope=parent['evidence_scope'],prior_evidence_id=parent['evidence_id'],original_locator=parent['evidence_locator'],limitations=['Parent is a coarse Phase07 actor/action pattern, not a complete proposition.','Unknown roles, quantities, time and negation are not filled from publication time or guessed.','Atomic action splitting does not establish semantic independence.']))
    return rows


def explicit_attribution(sentence,previous=None):
    # Institutions with possessives must be matched before a person's bare name.
    m=re.search(r"\b((?:Netanyahu|Eisenkot|Eizenkot)['’]s\s+(?:office|spokesperson|spokesman))\s+(?:said|says|stated|announced|confirmed|reported)\b",sentence,re.I)
    if m:return {'subject':m.group(1),'status':'explicit_institution_reporting_clause','content_truth_verified':False,'context_used':'same_sentence'}
    who=attributed(sentence)
    if who:return {'subject':who,'status':'explicit_person_reporting_clause','content_truth_verified':False,'context_used':'same_sentence'}
    # Do not resolve pronouns across sentences without a local coreference model.
    context_signal=bool(previous and re.search(r'\b(?:said|stated|office|spokesperson)\b',previous,re.I))
    return {'subject':None,'status':'unknown','content_truth_verified':False,'context_used':'previous_context_contains_possible_speaker_unresolved' if context_signal else 'adjacent_context_checked_no_unique_attribution'}


def facets(sentence,action):
    people=sorted(name for name,pat in PEOPLE.items() if re.search(pat,sentence,re.I));match=re.search(ACTION_PATTERNS.get(action,r'(?!)'),sentence,re.I)
    times=re.findall(r'\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|\d{4}-\d{2}-\d{2}|(?:Jan\w*|Feb\w*|Mar\w*|Apr\w*|May|Jun\w*|Jul\w*|Aug\w*|Sep\w*|Oct\w*|Nov\w*|Dec\w*)\s+\d{1,2}(?:,?\s+\d{4})?)\b',sentence)
    quantities=re.findall(r'\b\d+(?:\.\d+)?(?:\s*percent|%)?\b',sentence)
    location_candidates=[x for x in PLACES if re.search(r'\b'+re.escape(x)+r'\b',sentence,re.I)]
    result={'subject':None,'object':None,'people':people,'action_present':bool(match),'time':times[0] if len(times)==1 else None,'time_candidates':times,'location':None,'location_candidates':location_candidates,'quantities':quantities,'modality':'unresolved','negation':None,'role_complete':False,'attribution':explicit_attribution(sentence)['subject']}
    if not match:return result
    before=sentence[:match.start()];near=sentence[max(0,match.start()-45):match.end()+30]
    modal=re.search(r'\b(?:may|might|could|would|will|plans? to|expected to|to)\s+(?:have\s+)?(?:meet|form|discuss)\b',near,re.I)
    negative=re.search(r'\b(?:did not|didn.t|never|not)\s+(?:meet|met|form|discuss)\b|\bno\s+meeting\b',near,re.I)
    result['negation']=bool(negative)
    prefix=sentence[max(0,match.start()-35):match.start()]
    preceding_modal=bool(re.search(r'\b(?:may|might|could|would|will|to|expected to)\s+(?:have\s+)?$',prefix,re.I))
    result['modality']='planned_or_conditional' if preceding_modal else 'reported_past' if re.search(r'\b(?:met|discussed|formed|sent)\b',match.group(),re.I) or re.search(r'\bdid not\s*$',prefix,re.I) else 'unresolved'
    # Strict reciprocal meeting pattern: both named participants before the verb,
    # without an embedded reporting/relative clause. Other predicates stay partial.
    if action=='meeting' and len(people)==2 and all(re.search(PEOPLE[name],before,re.I) for name in people) and not re.search(r'\b(?:said|says|whether|who|according|denied)\b',before,re.I):
        result.update(subject=people[0],object=people[1],role_complete=True)
    elif action=='meeting' and len(people)==2:
        for subject in people:
            obj=next(x for x in people if x!=subject)
            if re.search(PEOPLE[subject]+r'\s+(?:had\s+)?(?:met|meets?|did not meet)\s+(?:with\s+)?'+PEOPLE[obj],sentence,re.I):result.update(subject=subject,object=obj,role_complete=True)
    if action=='coalition_proposal' and re.search(r'\bunity government\b',sentence,re.I):result['object']='unity_government'
    # A place anywhere in a historical/background paragraph is not the meeting location.
    if action=='meeting':
        for place in location_candidates:
            if re.search(r'\b(?:met|meeting)\b.{0,45}\b(?:in|at)\s+'+re.escape(place)+r'\b',sentence,re.I):result['location']=place
    return result


def hydrate(statement,sentence,version_status):
    f=facets(sentence,statement.action)
    statement.subject=f['subject'];statement.object=f['object'];statement.time=f['time'];statement.time_candidates=f['time_candidates'];statement.location=f['location'];statement.location_candidates=f['location_candidates'];statement.quantities=f['quantities'];statement.negation=f['negation'];statement.modality=f['modality'];statement.attribution=f['attribution'];statement.role_complete=f['role_complete'];statement.source_version_status=version_status
    statement.extraction_status='explicit_reciprocal_meeting_tuple' if f['role_complete'] else 'partial_source_facets_roles_unresolved'
    statement.limitations+=['Numbers/time/place mentions are preserved but may be unbound background context.','No original text snapshot exists for bitwise Phase07 version equality.','Meeting subject/object is a canonical reciprocal representation, not evidence of the initiator.']
    return statement


def equivalent_key(s):
    return (s.event_id,s.subject,s.action,s.object,s.location,s.time,s.modality,s.negation,s.attribution,tuple(s.quantities),s.statement_type)


def make_clusters(statements,vectors=None):
    groups=defaultdict(list)
    for s in statements:
        # Unknown roles or conditions cannot be assumed identical merely because text is similar.
        key=equivalent_key(s) if s.role_complete and s.time and s.negation is not None else ('unresolved',s.statement_id)
        groups[str(key)].append(s.statement_id)
    return [{'cluster_id':'statement_cluster_'+hashlib.sha256('|'.join(ids).encode()).hexdigest()[:16],'statement_ids':ids,'equivalence_status':'explicit_facet_identity_candidate' if len(ids)>1 else 'singleton_conditions_unresolved_or_unique','human_validated':False} for ids in groups.values()]


def evaluate(statement,sentence,context=None):
    f=facets(sentence,statement.action);checks={}
    required=set(statement.subject_candidates)-{'Israel','Iran','Saudi Arabia','United Nations','Lebanon'}
    checks['actor_mentions_match']=bool(required and required.issubset(set(f['people'])))
    checks['action_match']=f['action_present'];checks['roles_resolved']=statement.role_complete and f['role_complete']
    checks['subject_match']=bool(statement.subject and statement.subject==f['subject']);checks['object_match']=bool(statement.object and statement.object==f['object'])
    checks['time_match']=bool(statement.time and statement.time==f['time']);checks['time_resolved']=bool(statement.time and f['time'])
    checks['location_match']=statement.location is None or statement.location==f['location']
    checks['quantities_match']=statement.quantities==f['quantities'];checks['modality_match']=statement.modality!='unresolved' and statement.modality==f['modality']
    checks['negation_match']=statement.negation is not None and f['negation']==statement.negation
    checks['attribution_match']=statement.attribution is None or statement.attribution==f['attribution']
    if not f['action_present'] or (required and not(set(f['people'])&required)):return 'unrelated','required_action_or_actor_absent',checks
    core=all(checks[k] for k in ['actor_mentions_match','roles_resolved','subject_match','object_match','time_match','time_resolved','location_match','quantities_match','modality_match','attribution_match'])
    checks['context_reviewed']=context is not None
    checks['context_caution']=bool(context and re.search(r'\b(?:unconfirmed|not confirmed|denied (?:the )?meeting|whether (?:they|the two|Netanyahu|Eisenkot))\b',' '.join(context),re.I))
    if core and checks['negation_match'] and checks['context_caution']:return 'uncertain','adjacent_context_has_explicit_uncertainty_requires_review',checks
    if core and checks['negation_match']:return 'supports','limited_explicit_reciprocal_meeting_tuple_rule_match_not_NLI',checks
    if core and statement.negation is not None and f['negation'] is not None and statement.negation!=f['negation']:return 'contradicts','explicit_action_negation_diff_same_bound_tuple_requires_review',checks
    if checks['actor_mentions_match'] and checks['action_match']:return 'partially_supports','actor_action_signals_match_but_roles_time_or_conditions_incomplete',checks
    return 'uncertain','incomplete_or_ambiguous_proposition',checks


def classify(statement,evidence,attribution=None):
    supports=[x for x in evidence if x.relation=='supports' and x.context_reviewed and x.source_metadata_verified];contradicts=[x for x in evidence if x.relation=='contradicts' and x.context_reviewed and x.source_metadata_verified];origins={x.origin_id for x in supports if x.origin_identity_confirmed};independent={x.origin_id for x in supports if x.independent_origin_confirmed};unknown={x.origin_id for x in evidence if not x.origin_identity_confirmed and x.relation!='unrelated'}-{x.origin_id for x in evidence if x.origin_identity_confirmed};opposing={x.origin_id for x in contradicts if x.origin_identity_confirmed}
    status='INSUFFICIENT_EVIDENCE';reason='semantic_proposition_roles_or_independent_origin_not_established'
    if supports and contradicts and statement.time:status='CONFLICTING';reason='same_bound_tuple_has_explicit_support_and_action_negation_conflict'
    elif len(independent)>=2 and not contradicts:status='CORROBORATED';reason='multiple_confirmed_independent_origins_with_explicit_rule_support'
    elif statement.statement_type=='claim' and statement.attribution and supports and attribution and attribution.get('proposition_content_confirmed'):status='ATTRIBUTED_CLAIM';reason='speaker_and_reported_proposition_located_truth_not_independently_verified'
    elif origins and not contradicts:status='SINGLE_SOURCE_SUPPORTED';reason='at_least_one_identified_information_origin_supports_limited_tuple; republications_not_independent'
    return VerificationResult(statement_id=statement.statement_id,event_id=statement.event_id,supporting_article_count=len({x.article_id for x in supports}),supporting_origin_count=len(origins),confirmed_independent_origin_count=len(independent),unknown_origin_count=len(unknown),contradicting_origin_count=len(opposing),semantic_support_status='limited_explicit_tuple_rule_support_not_NLI' if supports else 'unresolved_partial_or_no_support',attribution_status=(attribution or {}).get('attribution_status','unknown'),evidence_scope=statement.evidence_scope,evidence_completeness='partial_API_text_no_full_snapshot_no_exhaustive_search',verification_status=status,verification_reason=reason,evidence_ids=[x.evidence_id for x in evidence],limitations=['No human gold labels, fact-verification accuracy or truth probability.','Missing information in partial text is not refutation or UNSUPPORTED.','Phase07 parent patterns may not define complete semantic propositions.'])


def search_decision(results,rounds_done,new_confirmed_independent_origins=0):
    reasons=sorted({r.verification_reason for r in results if r.verification_status in ['SINGLE_SOURCE_SUPPORTED','INSUFFICIENT_EVIDENCE','CONFLICTING']})
    return {'should_search':bool(reasons and rounds_done<2 and new_confirmed_independent_origins==0),'round_limit':2,'rounds_done':rounds_done,'reasons':reasons,'stop_reason':'two_round_cap' if rounds_done>=2 else 'independent_origin_found' if new_confirmed_independent_origins else None}
