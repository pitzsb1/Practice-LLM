"""Literal evidence observations plus explicitly labeled local rule interpretations."""
import re
from schemas.framing_analysis import FramingAnalysis,FramingObservation
from agents.event_clustering import ACTORS,PLACES
ALLOWED_TYPES={'headline','html_title','og_title','jsonld_headline','og_description','jsonld_description','subheadline','section_heading','lead_paragraph','rss_description','available_excerpt','full_article'}

RULES={
 'core_action':r'\b(?:to send troops|sends troops|send troops|meet|met|discuss|forming)\b',
 'actor':r'\b(?:Pakistan|Netanyahu|Eisenkot|Israel|Houthis|Houthi)\b',
 'target_or_place':r'\bSaudi Arabia\b',
 'uncertainty':r'\b(?:may|might|could|reportedly|allegedly)\b',
 'claim_attribution':r'\b(?:says|said|according to)\b',
 'responsibility_expression':r'\b(?:Houthi attacks|against Houthis|following Houthi attacks|amid Houthi attacks)\b',
 'evaluative_expression':r'\b(?:boost|bolster|strengthen|decisive|failed|controversial)\b',
 'emotional_expression':r'\b(?:horrific|brutal|outrageous|devastating)\b'}
FRAMES={'Security / Military':r'\b(?:troops|military|defen[cs]es?|attacks)\b',
 'Diplomacy / Cooperation':r'\b(?:pact|cooperation|alliance)\b','Humanitarian':r'\b(?:humanitarian|aid|famine)\b',
 'Political':r'\b(?:government|coalition|election)\b','Economic':r'\b(?:economy|economic|trade)\b',
 'Responsibility / Attribution':r'\b(?:Houthi attacks|says|said|according to)\b','Conflict':r'\b(?:attacks|war|conflict)\b'}

# Reuse general event vocabularies instead of binding the module to the two test events.
actor_terms=sorted({v.strip()for values in ACTORS.values()for v in values},key=len,reverse=True)
place_terms=sorted({v for values in PLACES.values()for v in values},key=len,reverse=True)
RULES['actor']=r'\b(?:'+'|'.join(re.escape(t)for t in actor_terms)+r')\b'
RULES['target_or_place']=r'\b(?:'+'|'.join(re.escape(t)for t in place_terms)+r')\b'
RULES['core_action']=r'\b(?:to send troops|sends troops|send troops|deploys?|deployment|meet|met|discuss|forming|attacks?|strikes?|announces?|warns?|signs?|releases?)\b'
RULES['responsibility_expression']=r'\b(?:(?:'+'|'.join(re.escape(t)for t in actor_terms)+r') attacks|according to|said|says)\b'
FRAMES['Responsibility / Attribution']=RULES['responsibility_expression']

def validate_analysis(analysis,evidence):
    known={i.evidence_id:i for i in evidence.evidence_items};rows=[]
    for observation in analysis.observations:
        item=known.get(observation.evidence_id)
        quote=bool(item and observation.evidence_text in item.text)
        literal=observation.statement==observation.evidence_text
        rule_known=observation.rule_id in RULES or observation.rule_id in {'frame:'+x for x in FRAMES}
        scope=(not analysis.full_article_analysis or evidence.evidence_scope=='A3')and bool(item and item.text_type in ALLOWED_TYPES)
        rows.append({'article_id':analysis.article_id,'evidence_id':observation.evidence_id,'category':observation.category,
            'evidence_id_exists':bool(item),'quote_located':quote,'literal_statement':literal,'scope_valid':scope,
            'detector_supported':quote and literal and rule_known and scope,
            'semantic_support':'rule_interpretation_unreviewed_not_proved_by_string_match'})
    return rows

def analyze_local(evidence):
    if evidence.processing_permission!='allowed'or evidence.evidence_scope=='skipped':
        return FramingAnalysis(article_id=evidence.article_id,event_id=evidence.event_id,source_name=evidence.source_name,source_country=evidence.source_country,
            evidence_scope=evidence.evidence_scope,analysis_status='skipped',method='permission_gate',limitations=['Scoped local processing authorization missing.'])
    observations=[];frames=set();status='unclear'
    for item in evidence.evidence_items:
        if item.text_type not in ALLOWED_TYPES:continue
        for category,pattern in RULES.items():
            for match in re.finditer(pattern,item.text,re.I):
                observations.append(FramingObservation(category=category,statement=match.group(),interpretation=category+'_lexical_observation',
                    evidence_id=item.evidence_id,evidence_text=match.group(),rule_id=category))
        for frame,pattern in FRAMES.items():
            match=re.search(pattern,item.text,re.I)
            if match:
                frames.add(frame)
                observations.append(FramingObservation(category='framing_type',statement=match.group(),interpretation=frame,
                    evidence_id=item.evidence_id,evidence_text=match.group(),rule_id='frame:'+frame))
        if item.text_type=='headline':
            if re.search(r'\bto send\b',item.text,re.I):status='planned_action_as_worded_not_verified_execution'
            elif re.search(r'\bmet\b',item.text,re.I):status='past_tense_report_not_verified_occurrence'
            elif re.search(r'\b(?:sends|meet)\b',item.text,re.I):status='headline_present_execution_status_unresolved'
    observed={o.category for o in observations}
    return FramingAnalysis(article_id=evidence.article_id,event_id=evidence.event_id,source_name=evidence.source_name,source_country=evidence.source_country,
        evidence_scope=evidence.evidence_scope,analysis_status='completed_local_rules',method='local_literal_rules_v1',observations=observations,
        framing_types=sorted(frames)or['Unclear'],action_status=status,
        missing_dimensions=[x for x in ['event_time','claim_attribution','emotional_expression','uncertainty']if x not in observed],
        limitations=['Lexical rule observations, not full-article framing or an assessment of publisher bias.',
            'Simple-present headline tense cannot establish whether an action was completed.',
            'Publication time is not occurrence time. Missing attribution is null/unknown, not inferred.',
            'String match locates evidence; semantic interpretation has not been independently evaluated.'])

def analyze_with_llm(evidence,client,budget,cost_preflight_confirmed=False):
    if not cost_preflight_confirmed:raise ValueError('Explicit cost preflight required')
    if not evidence.evidence_items or any(i.external_api_permission!='allowed'for i in evidence.evidence_items):raise ValueError('External transmission permission missing')
    payload=[{'evidence_id':i.evidence_id,'text_type':i.text_type,'text':i.text}for i in evidence.evidence_items]
    def action():
        response=client.with_options(max_retries=0).responses.parse(model='gpt-5.4-mini',
            input=[{'role':'system','content':'Analyze only supplied evidence. Cite evidence IDs. Headline observations do not represent full-article framing. Do not infer missing leads, subtitles or verified facts.'},
                   {'role':'user','content':str(payload)}],text_format=FramingAnalysis,max_output_tokens=1200)
        return {'success':bool(response.output_parsed),'analysis':response.output_parsed.model_dump()if response.output_parsed else None,
                'usage':response.usage.model_dump()if response.usage else None}
    return budget.run('openai_analysis',evidence.article_id,{'model':'gpt-5.4-mini','evidence_ids':[i.evidence_id for i in evidence.evidence_items]},action)
