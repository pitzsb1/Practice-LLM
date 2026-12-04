"""Phase 12.2 local publication graph. Checkpoints contain counts and IDs only."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import csv
import fcntl
import hashlib
import json
from pathlib import Path
from time import perf_counter
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import dotenv_values
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from openai import OpenAI

from agents.neutral_synthesis import synthesize
from agents.statement_verification import classify, search_decision
from agents.content_framing_analysis import analyze_local
from schemas.neutral_news import EditorialPlan
from schemas.cross_verification import EvidenceRelation, NormalizedStatement, VerificationResult
from tools.official_source_retriever import OfficialRetriever, facets, query_for, registry, same_event
from workflows.agent_runner import save
from workflows.agent_state import AgentState
from workflows.agent_tools import FUNCTION
from workflows.korean_briefing import fingerprint, localize
from workflows.news_agent import Budget, NewsAgent

CAPS = {'newsapi_ai': 12, 'gnews': 2, 'openai': 8, 'tavily': 0}
NODES = ('collection','discovery','ranking','retrieval','official_retrieval','content_validation',
         'analysis','framing','verification','evidence_decision','additional','synthesis',
         'output_validation','publication')
DATASETS = ('discovered_events','selected_events','retrieved_sources','evidence_cards',
            'source_independence','verification_results','generated_briefings','publication_results')


class SharedBudget(Budget):
    def __init__(self, path, caps=None):
        super().__init__()
        self.caps = caps or CAPS
        self.counts = dict.fromkeys(self.caps,0)
        self.path = path
        self.used = json.loads(path.read_text()) if path.exists() else dict.fromkeys(self.caps, 0)
        if any(type(self.used.get(k)) is not int or self.used[k] < 0 for k in self.caps):
            raise ValueError('invalid_automation_budget')

    def reserve(self, service):
        if self.used[service] >= self.caps[service]:
            raise RuntimeError('shared_budget_exhausted')
        self.used[service] += 1
        save(self.path, self.used)
        self.counts[service] += 1


class SingleEvidencePlan(EditorialPlan):
    headline_id: Literal['evidence-1']
    body_ids: list[Literal['evidence-1']]


def key_for(url):
    return 'auto_' + hashlib.sha256(url.encode()).hexdigest()[:24]


def utc():
    return datetime.now(timezone.utc)


def reason_for(exc):
    return type(exc).__name__


class Pipeline:
    def __init__(self, root, budget, progress=None):
        self.root = root
        self.budget = budget
        self.progress = progress or (lambda *_: None)
        self.now = utc()
        self.run_id = uuid4().hex
        self.news = NewsAgent(root, 'live', budget=budget)
        self.policies = registry(root)
        self.official = OfficialRetriever(self.policies, self.now)
        self.datasets = {name: [] for name in DATASETS}
        self.selected = []
        self.generated = []
        self.errors = []
        self.rounds = {}
        self.matched = {}
        self.cards = {}
        self.comparisons = {}
        self.press = {}
        self.stats = Counter()
        feed = root/'data/processed/automated_pipeline/feed.json'
        self.previous = json.loads(feed.read_text()) if feed.is_file() else {}
        self.trace = []

    def run(self):
        graph = StateGraph(AgentState)
        for name in NODES:
            graph.add_node(name, lambda state, node=name: self.step(node, state))
        graph.add_edge(START, NODES[0])
        for a, b in zip(NODES, NODES[1:]):
            if a != 'evidence_decision':
                graph.add_edge(a,b)
        graph.add_conditional_edges('evidence_decision', lambda state: state['next_node'],
                                    {'additional':'additional','synthesis':'synthesis'})
        graph.add_edge(NODES[-1], END)
        return graph.compile(checkpointer=InMemorySaver()).invoke(
            {'run_id':self.run_id,'thread_id':self.run_id,'execution_mode':'live',
             'started_at':self.now.isoformat(), 'api_budget':getattr(self.budget,'caps',CAPS),'node_execution_history':[]},
            {'configurable':{'thread_id':self.run_id}})

    def step(self, node, state):
        self.progress(node, 'running')
        start = utc()
        n = getattr(self,node)()
        row = {'node_name':node,'execution_status':'completed','started_at':start.isoformat(),
               'elapsed_seconds':round((utc()-start).total_seconds(),3),'output_record_count':n,
               'decision_reason': self.decision if node=='evidence_decision' else ''}
        self.trace.append(row)
        self.progress(node,'completed')
        return {'current_node':node,'node_execution_history':[*state['node_execution_history'],row],
                'api_usage':dict(self.budget.counts),
                'selected_event_id':self.selected[0]['event_id'] if self.selected else '',
                'next_node':self.decision if node=='evidence_decision' else '',
                'generation_level':max((doc['generation_level'] for doc in self.generated),default=0)}

    def collection(self):
        if self.budget.used['newsapi_ai'] >= CAPS['newsapi_ai']-1:
            self.news.work['search_stopped']='budget_or_free_quota_exhausted'
        self.rows = self.news.live_collection()
        self.stats['collected_articles']=len(self.rows)
        return len(self.rows)

    def discovery(self):
        self.clusters = self.news.live_discovery(self.rows)
        self.listing = self.official.listings()
        policy = self.policies['govuk']
        self.official_docs = {}
        if policy['metadata_access_allowed']=='allowed':
            for topic in policy['topics']:
                for doc in self.official.search_gov(topic):
                    if facets(doc['title'])['places'] or facets(doc['title'])['actors']:
                        self.official_docs[doc['url']] = doc
        # The publication of an official release is its own dated event. It can
        # seed discovery alongside media clusters without asserting it proves one.
        self.events = [
            {'event_id':key_for(doc['url']),'event_date':doc['date'].date().isoformat(),
             'title':doc['title'],'publication':doc,'article_count':0,'kind':'official_release'}
            for doc in self.official_docs.values()
        ]
        self.events.extend({'event_id':row['event_id'],'event_date':row['event_date'],
                            'title':row['representative_title'],'article_count':row['article_count'],
                            'kind':'media_cluster','article_ids':row['article_ids']}
                           for row in self.clusters)
        self.datasets['discovered_events'] = [self.event_meta(event) for event in self.events]
        return len(self.events)

    @staticmethod
    def event_meta(event):
        return {field:event[field] for field in ('event_id','event_date','article_count','kind')}

    def ranking(self):
        ranked = sorted((ev for ev in self.events if ev['kind']=='official_release'),
                        key=lambda item:item['event_date'],reverse=True)
        media = [ev for ev in self.events if ev['kind']=='media_cluster']
        self.selected = sorted([*ranked[:2], *media[:1]],key=lambda ev:ev['event_date'],reverse=True)
        self.datasets['selected_events'] = [self.event_meta(event) for event in self.selected]
        return len(self.selected)

    def retrieval(self):
        for event in self.selected:
            self.find_press(event)
        return sum(map(len,self.matched.values()))

    def find_press(self, event):
        from datetime import date
        sid = event['event_id']
        membership = set(event.get('article_ids', []))
        event_day = date.fromisoformat(event['event_date'])
        matches = []
        links = []
        for row in self.rows:
            published = datetime.fromisoformat(row['published_at'].replace('Z','+00:00'))
            if row['article_id'] not in membership and not same_event(
                event['title'],event_day,{'date':published,'title':row['title']}
            ):
                continue
            matches.append(row)
            netloc = urlsplit(row['canonical_url']).netloc
            allowed = next((policy for policy in self.policies.values()
                if policy['source_type']=='press' and policy['official_domain']==netloc
                and policy['local_display_allowed']=='allowed'),None)
            if allowed and row['collection_method']!='newsapi_ai':
                links.append({'name':allowed['source_name'],'country':allowed['country'],
                              'url':row['canonical_url'],'date':published.date().isoformat(),
                              'origin':'원천 독립성 미확인','scope':'RSS 제목으로 찾은 제한적 후보',
                              'relation':'headline_overlap_candidate'})
        self.matched[sid] = matches
        self.press[sid] = links

    def official_retrieval(self):
        for event in self.selected:
            self.find_official(event,0)
        return len(self.datasets['retrieved_sources'])

    def find_official(self, event, attempt):
        from datetime import date
        sid=event['event_id']
        query=query_for(event['title'],event['event_date'],attempt)
        if not query['text'] or query['text'] in self.rounds.get(sid,[]):
            return
        self.rounds.setdefault(sid,[]).append(query['text'])
        if event['kind']=='official_release':
            base=event['publication']
            docs=[base,*(doc for doc in self.listing if same_event(event['title'],base['date'].date(),doc))]
        else:
            docs=[*self.official.search_gov(query['text']),*self.listing]
            docs=[doc for doc in docs if same_event(event['title'],date.fromisoformat(event['event_date']),doc)]
        known={item['source_url'] for item in self.datasets['retrieved_sources'] if item['event_id']==sid}
        for doc in docs:
            if doc['url'] in known:
                continue
            known.add(doc['url'])
            self.datasets['retrieved_sources'].append({'event_id':sid,'source_id':doc['source_id'],
                'source_url':doc['url'],'published_at':doc['date'].isoformat(),
                'retrieval_method':doc['method'],'match':'exact_official_release' if doc is event.get('publication') else 'headline_overlap_candidate'})
        if event['kind']=='official_release' and sid not in self.cards:
            data=self.official.licensed_text(event['publication'])
            if data:
                self.build_card(event,data)

    def build_card(self,event,data):
        stamp, _, lead = data
        sid=event['event_id']
        event['event_date']=stamp.date().isoformat()
        doc=event['publication']
        policy=self.policies[doc['source_id']]
        anchors=facets(doc['title'])
        self.cards[sid] = {'evidence_id':sid+':lead','event_id':sid,'source_id':doc['source_id'],
            'source_name':policy['source_name'],'source_type':'official','source_url':doc['url'],
            'published_at':stamp.isoformat(),'event_date':stamp.date().isoformat(),
            'retrieval_method':doc['method'],'content_scope':'publisher_authored_press_release_lead',
            'relevant_actors':anchors['actors'],'relevant_location':anchors['places'],
            'relevant_action':anchors['action_terms'],'factual_candidates':[],
            'attributed_claims':['기관이 이 보도자료를 발행함'],
            'uncertainty':['발표 내용의 독립 사실 확인이 완료되지 않았습니다.'],
            'source_origin_id':doc['source_id'],'independence_status':'single_official_origin',
            'semantic_support_status':'exact_release_origin_and_extractive_text',
            'permission_status':{k:policy[k] for k in ('external_llm_processing_allowed','derived_output_allowed','local_display_allowed')},
            '_lead':lead,'_title':doc['title']}

    def content_validation(self):
        return len(self.cards)

    def analysis(self):
        for sid,card in self.cards.items():
            # Phase 07 runs on the permitted release lead, not on an entire article.
            try:
                policy={'temporary_processing_permission':'allowed', 'body_analysis_allowed':True,'analysis_permission':'allowed',
                        'external_api_permission':'allowed','local_analysis_permission':'allowed'}
                meta={'article_id':card['evidence_id'],'media_name':card['source_name'],
                      'url':card['source_url'],'source_country':'United Kingdom',
                      'published_at':card['published_at'],'title':card['_title']}
                result=analyze_local(meta,card['_lead'],{'event_id':sid,'representative_title':card['_title']},policy,self.now.isoformat())
                self.comparisons[sid]={'frame_counts':result.frame_signal_counts,'scope':card['content_scope'],
                                       'engine':'phase07_rules','statement_count':len(result.statements)}
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                self.errors.append({'event_id':sid,'stage':'analysis','reason':reason_for(exc)})
        return len(self.comparisons)

    def framing(self):
        return len(self.comparisons)

    def verification(self):
        self.datasets['evidence_cards'] = [
            {k:v for k,v in card.items() if not k.startswith('_')} for card in self.cards.values()
        ]
        self.datasets['source_independence'] = [
            {'event_id':sid,'source_origin_id':card['source_origin_id'],
             'status':card['independence_status'],'confirmed_independent_origins':0}
            for sid,card in self.cards.items()
        ]
        results = []
        for event in self.selected:
            sid = event['event_id']
            card = self.cards.get(sid)
            if card:
                result = verify_attribution(card)
                results.append(result.model_dump())
            else:
                results.append({'event_id':sid,'verification_status':'INSUFFICIENT_EVIDENCE',
                                'confirmed_independent_origin_count':0,'independent_semantic_review':False})
        self.datasets['verification_results'] = results
        return len(self.datasets['verification_results'])

    def evidence_decision(self):
        checks = [VerificationResult.model_validate(item) for item in self.datasets['verification_results']
                  if 'statement_id' in item]
        unresolved = search_decision(checks, 0)['should_search'] or any(
            item['verification_status'] in ('ATTRIBUTED_CLAIM','INSUFFICIENT_EVIDENCE')
            for item in self.datasets['verification_results'])
        self.decision='additional' if unresolved else 'synthesis'
        return len(self.selected)

    def additional(self):
        before=len(self.datasets['retrieved_sources'])
        for event in self.selected:
            for attempt in (1,2):
                self.find_official(event,attempt)
        self.analysis()
        self.verification()
        return len(self.datasets['retrieved_sources'])-before

    def synthesis(self):
        for event in self.selected:
            sid=event['event_id']
            if sid not in self.cards:
                self.errors.append({'event_id':sid,'stage':'synthesis','reason':'insufficient_licensed_same_event_evidence'})
                continue
            try:
                self.generated.append(self.generate(self.cards[sid]))
            except (RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                self.errors.append({'event_id':sid,'stage':'synthesis','reason':reason_for(exc)})
        self.localize_generated()
        return len(self.generated)

    def localize_generated(self):
        path=self.root/'data/processed/automated_pipeline/korean_presentations.json'
        prior=json.loads(path.read_text()) if path.exists() else {}
        pending=[row for row in self.generated if prior.get(row['event_id'],{}).get('fingerprint')!=fingerprint(row)]
        key=dotenv_values(self.root/'.env').get('OPENAI_API_KEY')
        translated={}
        if pending and key and CAPS['openai']-self.budget.used['openai']>=2:
            try:
                translated=localize(pending,self.policies,OpenAI(api_key=key,max_retries=0,timeout=45),
                                    lambda:self.budget.reserve('openai'),self.budget.tokens)
            except Exception as exc:
                self.errors.append({'stage':'localization','reason':reason_for(exc)})
        if translated:
            save(path,prior | translated)
        for row in pending:
            if row['event_id'] not in translated:
                self.errors.append({'event_id':row['event_id'],'stage':'localization','reason':'korean_version_unavailable'})

    def generate(self, evidence):
        policy=self.policies[evidence['source_id']]
        if any(policy[k]!='allowed' for k in ('derived_output_allowed','local_display_allowed')):
            raise ValueError('display_permission_missing')
        sid=evidence['event_id']
        short=evidence['_lead']
        title=f"{evidence['source_name']} 발표 | {evidence['_title']}"
        citation={'supporting_statement_ids':[sid+':attributed'],
                  'supporting_evidence_ids':[evidence['evidence_id']],
                  'source_urls':[evidence['source_url']], 'source_article_ids':[evidence['evidence_id']],
                  'source_origin':[evidence['source_origin_id']],'verification_status':'ATTRIBUTED_CLAIM',
                  'semantic_support_status':'exact_release_origin_and_extractive_text',
                  'attribution_required':True,'attribution_preserved':True}
        card={'title':title,'body':f"{evidence['source_name']} 보도자료는 다음과 같이 밝혔습니다. “{short}”",
              'context_tags':[],'citation':citation}
        cards={'evidence-1':card}
        previous = self.previous.get(sid,{})
        identical = previous.get('neutral_title')==title and previous.get('neutral_brief')==card['body']
        reusable = (identical and previous.get('generation_engine')=='A_openai_structured_planner'
                    and previous.get('validation',{}).get('rule_validation_passed'))
        plan=SingleEvidencePlan(headline_id='evidence-1',body_ids=['evidence-1']) if reusable else None
        if reusable:
            self.stats['llm_cache_hits']+=1
        key=dotenv_values(self.root/'.env').get('OPENAI_API_KEY')
        if not reusable and key and policy['external_llm_processing_allowed']=='allowed' and CAPS['openai']-self.budget.used['openai']>=4:
            try:
                plan=self.llm(OpenAI(api_key=key,max_retries=0,timeout=35),cards)
            except Exception as exc:
                self.errors.append({'event_id':sid,'stage':'openai','reason':reason_for(exc)})
        engine='A_openai_structured_planner' if plan else 'C_template'
        news,validation=synthesize({'event_id':sid,'event_title':title},cards,plan,
                                   engine=engine,display_permission='allowed')
        if not validation['rule_validation_passed'] or news.generation_level!=1:
            raise ValueError('generation_validation_failed')
        self.stats['llm_success']+=int(plan is not None and not reusable)
        ref={'name':evidence['source_name'],'country':policy['country'],'date':evidence['published_at'][:10],
             'url':evidence['source_url'],'kind':'official','scope':evidence['content_scope'],
             'origin':evidence['source_origin_id'],'supports_brief':True,'terms_url':policy['policy_reference'],
             'credit':'Contains public sector information licensed under the Open Government Licence v3.0.'}
        result=news.model_dump(mode='json')
        return result | {'run_id':self.run_id,'event_date':evidence['event_date'],'discovered_at':self.now.isoformat(),
            'updated_at':utc().isoformat(),'verification_status':'ATTRIBUTED_CLAIM','source_count':1,
            'execution_mode':'live','publication_status':'validated_local','local_display_policy':policy['source_id'],
            'sources':[ref],'overview':'공식 기관이 발행한 보도자료의 발췌 브리핑입니다.',
            'region':', '.join(evidence['relevant_location']) or 'Middle East',
            'media_comparison':self.press.get(sid, []),'official_framing':self.comparisons.get(sid,{}),
            'validation':validation,'evidence_cards':[next(item for item in self.datasets['evidence_cards'] if item['event_id']==sid)]}

    def llm(self,client,cards):
        tool=FUNCTION | {'description':'Retrieve the approved official press release evidence card.'}
        messages=[{'role':'user','content':'Retrieve the approved event evidence and return its card ID for title and brief.'}]
        self.budget.reserve('openai')
        first=client.responses.create(model='gpt-5.4-mini',input=messages,tools=[tool],
            tool_choice={'type':'function','name':tool['name']},store=False,max_output_tokens=250)
        self.budget.tokens(first.usage)
        calls=[item for item in first.output if item.type=='function_call']
        if len(calls)!=1 or calls[0].name!=tool['name']:
            raise ValueError('unexpected_tool_call')
        messages.extend(item.model_dump(exclude_none=True) for item in first.output)
        messages.extend([{'type':'function_call_output','call_id':calls[0].call_id,
                          'output':json.dumps(cards,ensure_ascii=False)},
                         {'role':'user','content':'Use evidence-1 once as both headline and the sole body card.'}])
        self.budget.reserve('openai')
        final=client.responses.parse(model='gpt-5.4-mini',input=messages,text_format=SingleEvidencePlan,
                                     store=False,max_output_tokens=250)
        self.budget.tokens(final.usage)
        plan=final.output_parsed
        if plan is None or plan.body_ids!=['evidence-1']:
            raise ValueError('invalid_structured_plan')
        return plan

    def output_validation(self):
        self.datasets['generated_briefings'] = self.generated.copy()
        return len(self.generated)

    def publication(self):
        self.datasets['publication_results'] = update_feed(
            self.root/'data/processed/automated_pipeline/feed.json',self.generated)
        return len(self.datasets['publication_results'])


def verify_attribution(card):
    sid = card['event_id']
    source_id = card['evidence_id']
    statement = NormalizedStatement(
        statement_id=sid+':attributed', parent_statement_id=sid+':release', event_id=sid,
        statement_type='claim', subject=card['source_name'], attribution=card['source_name'],
        action='published_release', source_article_ids=[source_id],
        evidence_scope=card['content_scope'], prior_evidence_id=source_id, original_locator={'scope':'lead'})
    evidence = EvidenceRelation(
        statement_id=statement.statement_id, article_id=source_id, evidence_id=source_id,
        source_url=card['source_url'], origin_id=card['source_origin_id'],
        origin_identity_confirmed=True, relation='supports', independent_origin_confirmed=False,
        semantic_support_status='explicit_release_attribution_only', retrieval_similarity=1,
        tfidf_similarity=1, checks={'publisher':True,'direct_lead_span':True}, sentence_index=0,
        start_char=0, end_char=len(card['_lead']), context_sentence_indices=[0],
        context_reviewed=True, source_metadata_verified=True,
        reason='publisher_origin_and_exact_lead_span')
    return classify(statement,[evidence],{'proposition_content_confirmed':True,
                                          'attribution_status':'official_publication_confirmed'})


def update_feed(path, articles):
    if not articles:
        return []
    previous=json.loads(path.read_text()) if path.exists() else {}
    outcomes=[]
    for row in articles:
        if (row.get('execution_mode')!='live' or row.get('display_permission')!='allowed'
                or row.get('publication_status')!='validated_local'
                or not row.get('validation',{}).get('rule_validation_passed')):
            continue
        sid=row['event_id']
        existing=previous.get(sid)
        if existing and existing['generation_level']>row['generation_level']:
            continue
        if existing and existing['neutral_brief']==row['neutral_brief'] and not (
            row.get('generation_engine')=='A_openai_structured_planner' and existing.get('generation_engine')!='A_openai_structured_planner'
        ):
            outcomes.append({'event_id':sid,'action':'unchanged','run_id':row['run_id']})
            continue
        previous[sid]=row
        outcomes.append({'event_id':sid,'action':'updated' if existing else 'added','run_id':row['run_id']})
    if any(x['action']!='unchanged' for x in outcomes):
        save(path,previous)
    return outcomes


def write_csv(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',encoding='utf-8',newline='') as handle:
        if keys:
            writer=csv.DictWriter(handle,fieldnames=keys)
            writer.writeheader()
            writer.writerows(rows)


def run_pipeline(root,progress=None):
    root=Path(root)
    log=root/'outputs/logs/automated_pipeline_run.json'
    log.parent.mkdir(parents=True,exist_ok=True)
    with (log.parent/'automated_pipeline.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        budget=SharedBudget(log.parent/'automated_pipeline_budget.json')
        pipe=Pipeline(root,budget,progress)
        start=perf_counter()
        failed=False
        try:
            pipe.run()
        except Exception as exc:
            failed=True
            pipe.errors.append({'stage':'pipeline','reason':reason_for(exc)})
        history=pipe.trace
        day=pipe.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        count=len(pipe.selected)
        publications=Counter(r['action'] for r in pipe.datasets['publication_results'])
        levels=Counter(str(r['generation_level']) for r in pipe.generated)
        levels['0']=count-len(pipe.generated)
        summary={'run_id':pipe.run_id,'execution_mode':'live','completed_at':utc().isoformat(),
                 'execution_status':'failed' if failed else 'completed',
                 'collected_articles':pipe.stats['collected_articles'],'discovered_events':len(pipe.events) if hasattr(pipe,'events') else 0,
                 'selected_events':count,'official_matches':len(pipe.datasets['retrieved_sources']),
                 'evidence_cards':len(pipe.cards),'confirmed_independent_origins':0,'llm_success':pipe.stats['llm_success'],
                 'llm_cache_hits':pipe.stats['llm_cache_hits'],
                 'generation_level':max((r['generation_level'] for r in pipe.generated),default=0),
                 'levels':{str(i):levels[str(i)] for i in range(4)},'publications':dict(publications),
                 'briefing_rate':len(pipe.generated)/count if count else 0,
                 'end_to_end_rate':sum(publications.values())/count if count else 0,
                 'elapsed_seconds':round(perf_counter()-start,3)}
        base=root/'data/processed/automated_pipeline'/day
        for name,rows in pipe.datasets.items():
            save(base/pipe.run_id/(name+'.json'),rows)
            save(base/(name+'.json'),rows)
        inputs=sum(x.get('input_tokens',0) for x in budget.usage)
        outputs=sum(x.get('output_tokens',0) for x in budget.usage)
        result={'summary':summary,'history':history,'errors':pipe.errors,'official_requests':pipe.official.audit,
                'retrieval_attempts':{k:{'initial':bool(v),'additional':max(0,len(v)-1)} for k,v in pipe.rounds.items()},
                'usage':{'requests':budget.counts,'budget':CAPS,'openai_usage':budget.usage,
                         'estimated_cost_usd':(inputs*.75+outputs*4.5)/1_000_000,
                         'provider_quota_before':pipe.news.work.get('quota_before')},
                'scope':'Phase 12.2 · Live'}
        save(log.parent/'automated_pipeline_runs'/(pipe.run_id+'.json'),result)
        save(log,result)
        evaluation=root/'outputs/evaluation/automated_pipeline'/day
        write_csv(evaluation/'pipeline_summary.csv',[summary])
        write_csv(evaluation/'retrieval_performance.csv',pipe.official.audit)
        write_csv(evaluation/'generation_performance.csv',[
            {'event_id':row['event_id'],'level':row['generation_level'],'engine':row['generation_engine']}
            for row in pipe.generated] or [{'event_id':'','level':0,'engine':'no_validated_brief'}])
        write_csv(evaluation/'execution_trace.csv',history)
        write_csv(evaluation/'api_usage.csv',[{'service':k,'requests':v,'input_tokens':inputs if k=='openai' else 0,
                                               'output_tokens':outputs if k=='openai' else 0}
                                               for k,v in budget.counts.items()])
        return result
