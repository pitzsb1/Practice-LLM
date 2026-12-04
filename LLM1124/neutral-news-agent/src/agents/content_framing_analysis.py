"""Local lexical analysis of transient content; no claims of semantic truth or full coverage."""
import re
from collections import Counter
from schemas.framing_comparison import ArticleComparisonAnalysis,EvidencePointer,StructuredStatement
from agents.headline_framing_analysis import RULES,FRAMES
from agents.event_expansion import expanded_elements

DISPLAY={'netanyahu':'Netanyahu','eisenkot':'Eisenkot','israel':'Israel','hamas':'Hamas','hezbollah':'Hezbollah','houthi':'Houthis','iran':'Iran','pakistan':'Pakistan','saudi':'Saudi Arabia','un':'United Nations','lebanon':'Lebanon','trump':'Trump'}
ACTOR_NAMES=r'(?:Benjamin Netanyahu|Gadi Eisenkot|Gadi Eizenkot|Netanyahu|Eisenkot|Eizenkot|Hamas|Hezbollah|Trump|Israeli military|Israeli government|Israeli army)'
ACTIONS={'meeting':r'\b(?:met|meet|meeting|talks|discuss(?:ed|ing)?|negotiations)\b','coalition_proposal':r'\b(?:unity government|unity coalition|broad coalition|forming a government|coalition agreement)\b','deployment':r'\b(?:deploy\w*|send troops|sent troops|sending troops)\b','attack':r'\b(?:attack\w*|airstrike\w*|bombing|missile strike)\b','ceasefire':r'\b(?:ceasefire|truce)\b','denial':r'\b(?:denied|denies|rejected|rejects|refused)\b'}
UNCERTAINTY=r'\b(?:may|might|could|reportedly|allegedly|unclear|unconfirmed|possible|potential|likely)\b'
LIMITS=['Private API-feasibility/local pipeline evaluation only; not general research or publication clearance.',
    'Rules and lexical signals, not a generative LLM analysis or semantic verification.',
    'Available API text may be partial; absent observations do not establish omission in the full article.',
    'Article statements remain candidates; repetition and string matches are not independent corroboration.',
    'Evidence offsets refer to transient retrieval; text/version snapshot not stored. Reacquisition may change offsets.']


def sentences(text):
    # Paragraph-aware conservative splitting; abbreviation boundaries may remain imperfect.
    spans=[]
    for match in re.finditer(r'[^\n]+',text):
        part=match.group();start=match.start();last=0
        for boundary in re.finditer(r'(?<=[.!?])\s+(?=[A-Z“"\[])',part):
            end=boundary.start();value=part[last:end].strip()
            if value:spans.append((start+last,start+end,value))
            last=boundary.end()
        value=part[last:].strip()
        if value:spans.append((start+last,start+len(part),value))
    return spans


def permission_satisfied(policy,field):
    return policy.get(field)=='allowed' or (policy.get(field)=='conditional' and policy.get('private_evaluation_conditions_satisfied') is True)


def route_engine(policy,quality_passed):
    if not quality_passed or not permission_satisfied(policy,'temporary_processing_permission'):return 'C_restricted'
    if policy.get('external_api_permission')=='allowed':return 'A_openai_structured'
    return 'B_local_rules'


def action_state(sentence):
    if re.search(r'\b(?:will|would|plan\w*|expected|proposed|to meet|to form)\b',sentence,re.I):return 'planned_or_proposed_as_worded'
    if re.search(r'\b(?:met|held|said|discussed|agreed|formed|sent)\b',sentence,re.I):return 'past_tense_report_not_verified_execution'
    if re.search(r'\b(?:ongoing|is meeting|are meeting|is discussing)\b',sentence,re.I):return 'in_progress_as_worded'
    return 'unclear'


def attributed(sentence):
    for pattern in [rf'\b({ACTOR_NAMES})\s+(?:has\s+)?(?:said|says|told|stated|warned|claimed|announced)\b',rf'\b(?:said|says|according to)\s+({ACTOR_NAMES})\b']:
        m=re.search(pattern,sentence,re.I)
        if m:return m.group(1)
    return None


def analyze_local(meta,text,event,policy,retrieved_at):
    base=dict(article_id=meta['article_id'],event_id=event['event_id'],source_name=meta['media_name'],source_country=meta['source_country'],title=meta['title'],source_url=meta['url'])
    if not permission_satisfied(policy,'temporary_processing_permission'):
        return ArticleComparisonAnalysis(**base,analysis_engine='C_restricted',analysis_status='skipped_permission',analysis_scope='none',limitations=LIMITS+['Scoped temporary local processing not authorized.'])
    frame_counts=Counter();actors=Counter();observations={k:[] for k in ['background','core_actions','responsibility_attribution','evaluative_expressions','emotional_expressions','uncertainty_expressions','cause_explanations','consequence_explanations']};pointers=[];statements=[];quotes=set();states=[]
    for idx,(start,end,sentence) in enumerate(sentences(text)):
        features=expanded_elements(sentence);names=sorted(DISPLAY.get(x,x) for x in features['actors']);actors.update(names)
        eid=f"{meta['article_id']}:sentence:{idx}"
        pointer=EvidencePointer(evidence_id=eid,article_id=meta['article_id'],source_url=meta['url'],sentence_index=idx,start_char=start,end_char=end,span_located=sentence.strip() in text[start:end],retrieved_at=retrieved_at)
        matched_frames=[frame for frame,pattern in FRAMES.items() if re.search(pattern,sentence,re.I)]
        frame_counts.update(matched_frames)
        action_labels=[label for label,pattern in ACTIONS.items() if re.search(pattern,sentence,re.I)]
        who=attributed(sentence)
        if who:quotes.add(who)
        cue_uncertain=sorted({x.lower() for x in re.findall(UNCERTAINTY,sentence,re.I)})
        item={'evidence_id':eid,'sentence_index':idx,'actors':names,'support_status':'literal_signal_located_semantic_role_unverified'}
        if action_labels:observations['core_actions'].append(item|{'action_labels':action_labels,'action_state':action_state(sentence)});states.append(action_state(sentence))
        for cat,rule in [('responsibility_attribution','responsibility_expression'),('evaluative_expressions','evaluative_expression'),('emotional_expressions','emotional_expression')]:
            if re.search(RULES[rule],sentence,re.I):observations[cat].append(item|{'rule_id':rule})
        if cue_uncertain:observations['uncertainty_expressions'].append(item|{'lexical_cues':cue_uncertain})
        for cat,pattern in [('background',r'\b(?:since|earlier|previous|last year|last month|after)\b'),('cause_explanations',r'\b(?:because|due to|as a result of|caused by)\b'),('consequence_explanations',r'\b(?:resulted in|led to|could lead|consequence|as a result)\b')]:
            if re.search(pattern,sentence,re.I):observations[cat].append(item|{'status':'lexical_candidate_not_causal_verification'})
        if matched_frames or action_labels or cue_uncertain or who:pointers.append(pointer)
        # Requiring an observed actor and action avoids filling the schema with ungrounded propositions.
        if not(names and action_labels) or len(sentence.split())<8 or len(statements)>=18:continue
        attribution_signal=bool(re.search(r'\b(?:said|says|told|according to|claimed|announced)\b',sentence,re.I))
        typ='claim' if attribution_signal else 'interpretation' if cue_uncertain or re.search(r'\b(?:risk|prospect|appears|analysts|opinion)\b',sentence,re.I) else 'fact_candidate'
        key='|'.join([','.join(names),','.join(action_labels),action_state(sentence)])
        statement=f"Article-reported action category: {', '.join(action_labels)}; observed actors: {', '.join(names)}; temporal wording: {action_state(sentence)}."
        if typ=='claim':statement+=' Attribution: '+(who or 'unresolved')+'.'
        if typ=='interpretation':statement+=' Evaluation or prediction cues present; proposition needs semantic review.'
        statements.append(StructuredStatement(statement_id=f"{meta['article_id']}:statement:{len(statements)}",article_id=meta['article_id'],event_id=event['event_id'],statement=statement,statement_type=typ,attributed_to=who,source_url=meta['url'],evidence_id=eid,evidence_scope='available_body_extent_unverified',extraction_method='local_sentence_actor_action_rules_no_generative_LLM',evidence_support_status='span_located_proposition_semantics_unverified',uncertainty=cue_uncertain,limitations=['Controlled analytical paraphrase, not a verbatim extract or a complete natural-language proposition.','Fact/Claim/Interpretation is a rule label requiring review; reported-speech attribution may be unresolved.'],proposition_key=key,evidence_locator=pointer))
    return ArticleComparisonAnalysis(**base,analysis_engine='B_local_rules',analysis_status='completed_local_rules_unreviewed',analysis_scope='available_API_body_private_evaluation_extent_unverified',core_event=event['representative_title'],main_actors=[x for x,n in actors.most_common()],action_state=Counter(states).most_common(1)[0][0] if states else 'unclear',emphasis=[x for x,n in frame_counts.most_common(3)],quotation_subjects=sorted(quotes),framing_types=sorted(frame_counts) or ['Unclear'],frame_signal_counts=dict(frame_counts),evidence=pointers,statements=statements,limitations=LIMITS,**observations)


def analyze_restricted(meta,event,reason):
    return ArticleComparisonAnalysis(article_id=meta['article_id'],event_id=event['event_id'],source_name=meta['media_name'],source_country=meta['source_country'],title=meta['title'],source_url=meta['url'],analysis_engine='C_restricted',analysis_status='skipped',analysis_scope='none',limitations=[reason])


def analyze_openai(meta,text,event,policy,client,reserve_call,model='gpt-5.4-mini',language='en'):
    if policy.get('external_api_permission')!='allowed':raise ValueError('Explicit external transmission permission required')
    if not permission_satisfied(policy,'temporary_processing_permission'):raise ValueError('Scoped processing permission required')
    reserve_call()  # Durable budget reservation occurs BEFORE any external request.
    display_language = (' Write central event, emphasis, statement text and limitations in natural Korean. '
                        'Keep structured category values and proposition keys unchanged.' if language=='ko' else '')
    response=client.with_options(max_retries=0).responses.parse(model=model,input=[{'role':'system','content':'Analyze only the supplied article. Return structured candidate observations, never verified facts. No source quotations or verbatim sentences. Evidence sentence offsets must be real. Do not infer missing attribution or whole-article completeness. Use analysis_engine=A_openai_structured and disclose unreviewed semantics.'+display_language},{'role':'user','content':__import__('json').dumps({'event':event,'metadata':meta,'article_text':text},default=str)}],text_format=ArticleComparisonAnalysis,max_output_tokens=3500)
    result=response.output_parsed
    if result is None:raise ValueError('No structured analysis returned')
    # Reject identity drift, fabricated evidence pointers, or copied full source sentences before persistence.
    if result.article_id!=meta['article_id'] or result.event_id!=event['event_id']:raise ValueError('Output identity mismatch')
    for evidence in result.evidence:
        if not(0<=evidence.start_char<evidence.end_char<=len(text)):raise ValueError('Evidence offset out of range')
    if policy.get('raw_storage_permission')!='allowed':
        output=result.model_dump_json().lower()
        if any(len(s.split())>=12 and s.lower() in output for _,_,s in sentences(text)):raise ValueError('Output contains unauthorized source sentence')
    result.analysis_engine='A_openai_structured';result.analysis_status='completed_llm_unreviewed'
    return result, response.usage.model_dump() if response.usage else None
