"""Offline comparison with fixed, independently written structured evidence fixtures."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from agents.neutral_synthesis import render_card, synthesize
from agents.statement_verification import classify
from tools.generation_validator import validate_output
from agents.neutral_synthesis import readiness, template_plan
from workflows.news_agent import NewsAgent
from tempfile import TemporaryDirectory
import json

METHODS = ('single', 'multi', 'proposed')
VARIANTS = ('full', 'without_independence', 'without_retrieval', 'without_validation')


def read(path):
    return json.loads(path.read_text())


def relation(target, article):
    observed = article['reported']
    context = ('subject', 'object', 'action', 'time', 'modality')
    if any(target[k] != observed[k] for k in context):
        return 'unrelated'
    if any(target[k] != observed[k] for k in ('negation', 'quantities')):
        return 'contradicts'
    return 'supports'


def refs_for(articles, rels, collapse=True):
    return [{
        'article_id': a['article_id'], 'origin_id': a['origin'] if collapse else a['article_id'],
        'evidence_id': a['article_id']+'-e', 'source_url': 'https://example.invalid/'+a['article_id'],
        'relation': rels[a['article_id']],
    } for a in articles]


def make_news(case, statement, status, articles, rels, collapse=True):
    sid = case['id']
    refs = refs_for(articles, rels, collapse)
    if status != 'CONFLICTING':
        refs = [r for r in refs if r['relation'] == 'supports']
    if not refs or status == 'INSUFFICIENT_EVIDENCE':
        return None, {}, None
    card = render_card({
        'statement': statement, 'verification': {'verification_status': status,
            'semantic_support_status': 'structured_fixture_eval'},
        'refs': refs, 'member_ids': [sid],
    })
    if not card:
        return None, {}, None
    cards = {sid: card}
    plan = template_plan(cards, readiness(cards))
    news, _ = synthesize({'event_id': sid, 'event_title': '가상 실습 사건'}, cards, plan)
    if case['force_unsupported_number']:
        news.neutral_brief = news.neutral_brief.rstrip('.') + ', 참석자는 99명이었다.'
    return news, cards, plan


class FixtureGraph(NewsAgent):
    """Replace collection and text analysis with controlled records while using graph routing."""
    def __init__(self, root, case, variant='full'):
        super().__init__(root, 'live')
        self.case = case
        self.variant = variant
        self.active = [a for a in case['articles'] if a['stage'] == 'initial' and a['allowed']]
        self.work.update(remaining=0 if case['budget_exhausted'] else 5,
                         policy={} if case['type']=='permission_restricted' else {'synthetic':True})

    def initial(self):
        return super().initial() | {'search_round':self.case['initial_round']}

    def live_collection(self):
        return list(self.active)

    def live_discovery(self, rows):
        return [{'event_id':self.case['id'],'representative_title':'가상 사건'}] if self.case['event_available'] else []

    def live_retrieve(self):
        self.work['article_metadata'] = list(self.active)

    def live_validate(self):
        return len(self.active)

    def live_analysis(self):
        self.work['article_analyses'] = []
        self.work['fact_candidates'] = [self.case['target']]

    def framing(self, state):
        self.work['framing_comparison'] = [a['framing'] for a in self.active]
        return 'verification', 'structured_fixture_emphasis', len(self.active), len(self.active)

    def can_search(self, state):
        if self.variant == 'without_retrieval':
            return False, 'evaluation_ablation'
        return super().can_search(state)

    def live_expand(self):
        existing = {a['origin_group'] for a in self.active}
        extra = [a for a in self.case['articles'] if a['stage']=='additional'
                 and a['allowed'] and a['origin_group'] not in existing]
        self.active.extend(extra)
        if not extra:
            self.work['search_stopped']='no_new_eligible_or_nonduplicate_evidence'
        return len(extra)

    def live_verify(self):
        case = self.case
        target = case['target']
        rels = {a['article_id']:relation(target,a) for a in self.active}
        speakers = {a['speaker'] for a in self.active if a['speaker'] and rels[a['article_id']]=='supports'}
        speaker = next(iter(speakers)) if len(speakers)==1 and case['claim'] else None
        collapse = self.variant != 'without_independence'
        evidence = [
            SimpleNamespace(**r, context_reviewed=True, source_metadata_verified=True,
                            independent_origin_confirmed=True, origin_identity_confirmed=True)
            for r in refs_for(self.active,rels,collapse)
        ]
        statement = SimpleNamespace(statement_id=case['id'],event_id=case['id'],time=target['time'],
                                    statement_type='claim' if case['claim'] else 'fact_candidate',
                                    attribution=speaker,evidence_scope='synthetic')
        verdict = classify(statement,evidence,{'attribution_status':'confirmed' if speaker else 'unknown',
                                              'proposition_content_confirmed':bool(speaker)})
        status = verdict.verification_status
        if case['claim'] and not speaker:
            status='INSUFFICIENT_EVIDENCE'
        self.work.update(
            verification_results=[verdict.model_dump() | {'verification_status':status}],
            rels=rels, speaker=speaker, status=status,
            origin_count=len({r.origin_id for r in evidence if r.relation=='supports'}),
        )

    def synthesis(self,state):
        case=self.case
        status=self.work.get('status','INSUFFICIENT_EVIDENCE')
        news,cards,plan = make_news(case,case['target'] | {'attribution':self.work.get('speaker')},
                                   status,self.active,self.work.get('rels',{}),
                                   self.variant!='without_independence')
        self.work.update(eval_draft=news,eval_cards=cards,eval_plan=plan)
        return 'output_validation','fixed_korean_template',len(cards),int(bool(news))

    def output_validation(self,state):
        news=self.work['eval_draft']
        if news is None:
            return 'final','no_renderable_statement',0,0
        report=validate_output(news,self.work['eval_plan'],self.work['eval_cards'])
        self.work['validation']=report
        if self.variant=='without_validation' or report['rule_validation_passed']:
            self.work['news']=news.model_dump()
            return 'final','evaluation_validation_disabled' if self.variant=='without_validation' else 'rule_and_citation_checks_passed',1,1
        return ('synthesis' if state['generation_retry_count']<1 else 'final'),'generation_validation_failure',1,0


def baseline(case, method, picked=None):
    initial=[a for a in case['articles'] if a['stage']=='initial' and a['allowed']]
    articles=initial if method=='multi' else ([initial[picked or 0]] if initial else [])
    if not articles:
        return None,'INSUFFICIENT_EVIDENCE',0,None,{}
    # Prefer the most repeated explicit report. Stable order resolves ties.
    fingerprints=[json.dumps(a['reported'],sort_keys=True) for a in articles]
    best=Counter(fingerprints).most_common(1)[0][0]
    winning=[a for a,f in zip(articles,fingerprints) if f==best]
    t=winning[0]['reported']
    speaker=winning[0]['speaker']
    status=('ATTRIBUTED_CLAIM' if speaker and case['claim'] else 'INSUFFICIENT_EVIDENCE'
            if case['claim'] else 'CORROBORATED' if len(winning)>1 else 'SINGLE_SOURCE_SUPPORTED')
    rels={a['article_id']:'supports' for a in winning}
    # Use names for single attribution, while the baseline counts article IDs as separate votes.
    news,_,_=make_news(case,t | {'attribution':speaker},status,winning,rels,collapse=True)
    return news.model_dump() if news else None,status,len(winning),t,rels


def score(case, gold, news, status, count, selected_tuple, evidence_rels, method):
    citations=[] if not news else [c for c in news['citations'] if c['generated_sentence_id'].startswith('body')]
    brief=news.get('neutral_brief') or '' if news else ''
    injected='99명' in brief
    total=int(bool(brief))+int(injected)
    supporting_links={a for c in citations for a in c['source_article_ids']
                      if gold['gold_evidence_relations'].get(a)=='supports'}
    correct=bool(brief and selected_tuple==gold['gold_statements'][case['id']]
                 and supporting_links and gold['required_information'])
    linked=sum(any(eid == aid+'-e' and aid in gold['gold_evidence_relations']
                   for eid, aid in zip(c['supporting_evidence_ids'], c['source_article_ids'])) for c in citations)
    requires=bool(brief and (gold['gold_verification_status']!='CORROBORATED'))
    required_names={gold['gold_source_origins'][a] for a in supporting_links}
    attribution=bool(requires and required_names and any(f'{name}는' in brief or f'{name} 보도' in brief for name in required_names))
    if gold['gold_verification_status']=='ATTRIBUTED_CLAIM':
        attribution=attribution and bool(gold['gold_attribution'] and gold['gold_attribution'] in brief)
    divide=lambda n,d:n/d if d else None
    allowed={a['article_id'] for a in case['articles'] if a['allowed']
             and (a['stage']=='initial' or a['article_id'] in evidence_rels)}
    gold_origins={gold['gold_independence_groups'][a] for a in allowed if gold['gold_evidence_relations'][a]=='supports'}
    return {
        'case_id':case['id'],'type':case['type'],'method':method,'status':status,
        'gold_status':gold['gold_verification_status'],'generation_level':news['generation_level'] if news else 0,
        'expected_generation_level':gold['expected_generation_level'],
        'citation_coverage':divide(linked,total),'evidence_support_rate':divide(int(correct),total),
        'unsupported_statement_rate':divide(total-int(correct),total),
        'information_coverage':divide(int(correct),len(gold['required_information'])),
        'attribution_preservation_rate':divide(int(attribution),int(requires)),
        'source_count':count,'gold_source_count':len(gold_origins),'source_count_error':abs(count-len(gold_origins)),
        'duplicate_overcount':max(0,count-len(gold_origins)),
        'verification_status_matches':status==gold['gold_verification_status'],
        'generation_level_matches':(news['generation_level'] if news else 0)==gold['expected_generation_level'],'unsupported_added':int(injected),
        'incorrect_attribution':int(requires and not attribution),'generated_factual_units':total,
        'brief':brief,
    }


def run_case(root, case, gold, variant='full'):
    agent=FixtureGraph(root,case,variant)
    state=agent.run()
    work=agent.work
    news=work.get('news')
    relations=work.get('rels',{})
    row=score(case,gold,news,work.get('status','INSUFFICIENT_EVIDENCE'),
              work.get('origin_count',0),case['target'],relations,variant)
    decisions=state['decision_history']
    first=next((d for d in decisions if d['node']=='evidence_decision'), None)
    if first is None:
        first=next(d for d in decisions if d['node'] in ('selection','content_validation') and d['next']=='final')
    route={'case_id':case['id'],'type':case['type'],'expected':gold['expected_routing'],
           'actual':first['next'],'matches':gold['expected_routing']==first['next'],
           'reason':first['reason'],'terminal_reason':decisions[-2]['reason'],
           'path':' → '.join(d['node'] for d in decisions),'search_round':state['search_round'],
           'additional_searches_executed':sum(d['node']=='additional' for d in decisions),
           'new_candidates':sum(h['output_record_count'] for h in state['node_execution_history'] if h['node_name']=='additional'),
           'generation_retries':state['generation_retry_count']}
    row.update(validation_failed=work.get('validation',{}).get('rule_validation_passed') is False,
               additional_searches_executed=route['additional_searches_executed'],
               new_candidates=route['new_candidates'])
    return row, route


def recovery(root):
    from langgraph.checkpoint.sqlite import SqliteSaver

    def pause(agent):
        state = agent.initial() | {'search_round':1}
        return agent.graph.invoke(state,agent.config,interrupt_before=['retrieval'])

    def inspect(agent, config, paused, backend):
        before = agent.graph.get_state(config)
        final = agent.graph.invoke(None,config)
        history = [r['node_name'] for r in final['node_execution_history']]
        snapshots = list(agent.graph.get_state_history(config))
        forbidden = {'bodies','article_metadata','article_analyses','synthesis_input','raw_text'}
        return {'backend':backend,'pending':list(before.next),'resumed_status':final['execution_status'],
                'same_thread':paused['thread_id']==final['thread_id'],
                'checkpoints_checked':len(snapshots),
                'checkpoint_content_filter_passed':all(not forbidden & set(x.values) for x in snapshots),
                'no_duplicate_nodes':len(history)==len(set(history)),
                'search_round_preserved':final['search_round']==paused['search_round']==1,
                'api_budget_preserved':final['api_budget']==paused['api_budget'],
                'api_usage_preserved':final['api_usage']==paused['api_usage'],
                'citation_links_preserved':len(agent.work['news']['citations'])==2 and
                                           agent.work['validation']['graph_citation_passed'],
                'scope':'Replay only'}

    memory=NewsAgent(root,'replay')
    rows=[inspect(memory,memory.config,pause(memory),'memory')]
    with TemporaryDirectory() as path:
        database=str(Path(path)/'evaluation.sqlite')
        with SqliteSaver.from_conn_string(database) as saver:
            agent=NewsAgent(root,'replay',checkpointer=saver)
            config=agent.config
            paused=pause(agent)
        with SqliteSaver.from_conn_string(database) as saver:
            agent=NewsAgent(root,'replay',checkpointer=saver)
            snapshot=agent.graph.get_state(config)
            agent.work['event']=next(x for x in agent.phase_file('framing_comparison','selected_events.json')
                                    if x['event_id']==snapshot.values['selected_event_id'])
            rows.append(inspect(agent,config,paused,'sqlite'))
    return rows


def real_case(root, day):
    root=Path(root)
    phase=root/'data/processed'
    load=lambda name,file:read(phase/name/day/file)
    meta=load('framing_comparison','article_metadata.json')
    import csv
    with (phase/'framing_comparison'/day/'source_independence.csv').open(encoding='utf-8-sig') as handle:
        origins=Counter(x['independence_status'] for x in csv.DictReader(handle))
    cross=load('cross_verification','verification_results.json')
    clusters=load('cross_verification','statement_clusters.json')
    synthesis=load('cross_verification','neutral_synthesis_input.json')
    replay=load('agent_runs', 'replay/final_news.json')['private_preview']
    facts=load('framing_comparison','fact_candidates.json')
    claims=load('framing_comparison','attributed_claims.json')
    statuses=Counter(r['verification_status'] for r in cross)
    return [{
        'event_id':synthesis['event_id'],'input_articles':len(meta),
        'media':len({x['media_name'] for x in meta}),
        'countries':len({x['source_country'] for x in meta if x['source_country']}),
        'wire_republication':origins['syndicated_reporting'],
        'probable_duplicate':origins['probable_duplicate'],'unknown_independence':origins['independence_unknown'],
        'confirmed_independent_origins':synthesis['source_independence_summary']['confirmed_independent_origins'],
        'input_statements':len(facts)+len(claims),'atomic_records':len(cross),'clusters':len(clusters),
        'single_source':statuses['SINGLE_SOURCE_SUPPORTED'],'insufficient':statuses['INSUFFICIENT_EVIDENCE'],
        'corroborated':statuses['CORROBORATED'],'unique_brief_statements':len(replay['single_source_information']),
        'generation_level':replay['generation_level'],'citation_units':len(replay['citations']),
        'single_and_multi_baseline':'skipped_missing_equivalent_per_article_source_inputs',
        'semantic_gold_score':None,
    }]


def runtime_review(root, day):
    import csv
    root=Path(root)
    history=root/'outputs/evaluation/agent_integration'/day/'node_execution_summary.csv'
    with history.open(encoding='utf-8-sig') as handle:
        timings=list(csv.DictReader(handle))
    base=root/'data/processed/agent_runs'/day
    run_rows=[]; costs=[]
    for mode in ('replay','synthetic','live'):
        report=read(base/mode/'run_summary.json')
        usage=read(base/mode/'api_usage.json')
        trace=read(base/mode/'node_execution_history.json')
        counts=Counter({node['node_name']:node['output_record_count'] for node in trace})
        run_rows.append({'mode':mode,'seconds':report['elapsed_seconds'],
            'collection_records':counts['collection'],'processed_articles':counts['analysis'],
            'search_rounds':report['search_round'],'generation_level':report['generation_level'],
            'newsapi_logged_requests':usage['requests']['newsapi_ai'],
            'openai_requests':usage['requests']['openai']})
        costs.append({'mode':mode,'openai_input_tokens':sum(x['input_tokens'] for x in usage['openai_usage']),
            'openai_output_tokens':sum(x['output_tokens'] for x in usage['openai_usage']),
            'openai_cost_usd_estimate':usage['estimated_cost_usd'] if mode!='live' else 0,
            'newsapi_exact_completed_run_requests':usage['requests']['newsapi_ai'],
            'newsapi_phase10_request_upper_bound':8 if mode=='live' else 0,
            'newsapi_phase10_account_token_delta':4 if mode=='live' else 0,
            'newsapi_currency_cost':None if mode=='live' else 0})
    return run_rows,costs,timings
