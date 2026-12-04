"""LangGraph orchestration over reusable Phase 04–09 functions."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from functools import partial
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver

from workflows.agent_state import AgentState
from agents.neutral_synthesis import prepare, generate_news, synthesize
from schemas.neutral_news import NeutralNews
from tools.evidence_selector import BUCKETS

NODES = ('collection', 'discovery', 'selection', 'retrieval', 'content_validation',
         'analysis', 'framing', 'verification', 'evidence_decision', 'additional',
         'synthesis', 'output_validation', 'final')
LIMITS = {'newsapi_ai': 10, 'gnews': 2, 'openai': 5, 'tavily': 0}


def utc():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(path.read_text())


class Budget:
    def __init__(self):
        self.counts = dict.fromkeys(LIMITS, 0)
        self.usage = []
    def reserve(self, service):
        if self.counts[service] >= LIMITS[service]:
            raise RuntimeError('api_budget_exhausted')
        self.counts[service] += 1
    def tokens(self, usage):
        if usage:
            self.usage.append(usage.model_dump())


class NewsAgent:
    def __init__(self, root, mode, day='2026-11-30', budget=None, client=None, checkpointer=None):
        self.root = Path(root)
        self.mode = mode
        self.day = day
        self.budget = budget or Budget()
        self.start_counts = self.budget.counts.copy()
        self.client = client
        self.work = {}  # Thread-scoped by runner instance. Never passed to the checkpointer.
        self.phase = self.root / 'data/processed'
        self.permission = {'external_actual': False, 'public_display': 'unknown',
                           'raw_checkpoint': False}
        self.graph = self.compile(checkpointer)
        self.config = {'configurable': {'thread_id': uuid4().hex}, 'recursion_limit': 40}

    def compile(self, checkpointer=None):
        graph = StateGraph(AgentState)
        for name in NODES:
            graph.add_node(name, partial(self.node, name))
        graph.add_edge(START, 'collection')
        for name in NODES[:-1]:
            targets = {
                'selection': ['retrieval', 'final'],
                'content_validation': ['analysis', 'additional', 'final'],
                'evidence_decision': ['additional', 'synthesis', 'final'],
                'additional': ['content_validation', 'synthesis', 'final'],
                'output_validation': ['synthesis', 'final'],
            }.get(name, [NODES[NODES.index(name) + 1], 'final'])
            graph.add_conditional_edges(name, lambda state: state['next_node'], {x:x for x in targets})
        graph.add_edge('final', END)
        return graph.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())

    def initial(self):
        thread = self.config['configurable']['thread_id']
        return dict(run_id=thread, thread_id=thread, execution_mode=self.mode,
                    started_at=utc(), execution_status='running', search_round=0,
                    max_search_rounds=2, generation_retry_count=0, max_generation_retries=1,
                    api_budget=LIMITS.copy(), permission_status=self.permission,
                    warnings=[], errors=[], node_execution_history=[], decision_history=[], record_counts={})

    def run(self):
        try:
            return self.graph.invoke(self.initial(), self.config)
        finally:
            self.clear_transient()

    def clear_transient(self):
        self.work.pop('bodies', None)
        for key in ('retriever', 'candidate_sets'):
            self.work.pop(key, None)

    def node(self, name, state):
        t = perf_counter()
        started = utc()
        before = self.budget.counts.copy()
        updates = {}
        status = 'completed'
        try:
            target, reason, n_in, n_out = getattr(self, name)(state)
            if self.mode == 'replay' and name in NODES[:8]:
                status = 'replayed'
            if name == 'additional':
                updates['search_round'] = state['search_round'] + 1
            if name == 'output_validation' and target == 'synthesis':
                updates['generation_retry_count'] = state['generation_retry_count'] + 1
        except Exception as exc:
            target, reason, n_in, n_out = 'final', type(exc).__name__, 0, 0
            status = 'failed'
            updates['errors'] = state['errors'] + [{'node': name, 'type': reason}]
        history = {'node_name': name, 'execution_status': status, 'started_at': started,
                   'completed_at': utc(), 'elapsed_seconds': round(perf_counter()-t, 5),
                   'input_record_count': n_in, 'output_record_count': n_out,
                   'selected_next_node': target, 'decision_reason': reason,
                   'api_usage': {k: self.budget.counts[k]-before[k] for k in LIMITS},
                   'warnings': [], 'errors': [reason] if status == 'failed' else []}
        updates.update(current_node=name, next_node=target,
                       node_execution_history=state['node_execution_history']+[history],
                       decision_history=state['decision_history']+[{'node':name,'next':target,'reason':reason}],
                       api_usage={k:self.budget.counts[k]-self.start_counts[k] for k in LIMITS},
                       record_counts=state['record_counts'] | {name:n_out})
        if self.work.get('event'):
            updates['selected_event_id'] = self.work['event']['event_id']
        if name == 'final':
            updates.update(execution_status='brief_generated' if self.work.get('news') else 'limited',
                           completed_at=utc(), generation_level=self.work.get('news', {}).get('generation_level', 0))
        return updates

    def phase_file(self, directory, filename):
        return read(self.phase / directory / self.day / filename)

    def collection(self, state):
        if self.mode == 'replay':
            articles = read(self.root / f'data/raw/latest_news/{self.day}/articles_metadata.json')
        elif self.mode == 'synthetic':
            articles = [{'article_id': 'fixture-article'}]
        else:
            articles = self.live_collection()
        self.work['collected_articles'] = articles
        return 'discovery', 'metadata_loaded', 0, len(articles)

    def discovery(self, state):
        rows = self.work['collected_articles']
        if self.mode == 'replay':
            events = self.phase_file('news_api_experiment', 'discovered_events.json')
            self.work['normalized_articles'] = self.phase_file('news_api_experiment', 'normalized_articles.json')
        elif self.mode == 'synthetic':
            events = [{'event_id': 'fixture-workshop', 'representative_title': '가상 공방 회동'}]
        else:
            events = self.live_discovery(rows)
        self.work['discovered_events'] = events
        return 'selection', 'event_candidates_prepared', len(rows), len(events)

    def selection(self, state):
        events = self.work['discovered_events']
        if self.mode == 'replay':
            ids = {x['event_id'] for x in self.phase_file('framing_comparison','selected_events.json')}
            event = next((x for x in events if x['event_id'] in ids), None)
        else:
            event = next(iter(events), None)
        self.work['event'] = event
        self.work['selected_event_title'] = event.get('representative_title') if event else None
        return ('retrieval' if event else 'final',
                'single_event_selected' if event else 'no_eligible_event', len(events), int(bool(event)))

    def retrieval(self, state):
        if self.mode == 'replay':
            self.work['article_metadata'] = self.phase_file('framing_comparison','article_metadata.json')
        elif self.mode == 'synthetic':
            self.work['article_metadata'] = self.work['collected_articles']
        else:
            self.live_retrieve()
        n = len(self.work.get('article_metadata', []))
        return 'content_validation', 'metadata_references_loaded', 1, n

    def content_validation(self, state):
        if self.mode == 'replay':
            import pandas as pd
            frame = pd.read_csv(self.phase/'framing_comparison'/self.day/'content_validation.csv')
            self.work['content_validation_results'] = frame.to_dict('records')
            count = int(frame['quality_passed'].sum())
        elif self.mode == 'synthetic':
            count = 1
        else:
            count = self.live_validate()
        if count:
            return 'analysis', 'eligible_articles', len(self.work.get('article_metadata', [])), count
        allowed, reason = self.can_search(state)
        return ('additional' if allowed else 'final', reason, 0, 0)

    def analysis(self, state):
        if self.mode == 'replay':
            for key, file in [('article_analyses','article_framing_analyses'),('fact_candidates','fact_candidates'),
                              ('claim_candidates','attributed_claims'),('interpretations','interpretations')]:
                self.work[key] = self.phase_file('framing_comparison',file+'.json')
        elif self.mode == 'live':
            self.live_analysis()
        n = len(self.work.get('article_analyses', []))
        return 'framing', 'article_records_ready', len(self.work.get('article_metadata', [])), n

    def framing(self, state):
        if self.mode == 'replay':
            out = self.phase_file('framing_comparison','event_framing_comparisons.json')
        elif self.mode == 'live':
            from agents.event_framing_comparison import compare_event
            out = [compare_event(self.work['event'],self.work['article_analyses'],self.work['origins'])]
        else:
            out=[]
        self.work['framing_comparison'] = out
        return 'verification', 'framing_available_separately', len(self.work.get('article_analyses', [])), len(out)

    def verification(self, state):
        if self.mode == 'replay':
            self.work['synthesis_input'] = self.phase_file('cross_verification','neutral_synthesis_input.json')
            self.work['relations'] = self.phase_file('cross_verification','statement_evidence_mapping.json')
            self.work['normalized_statements'] = self.phase_file('cross_verification','normalized_statements.json')
            self.work['verification_results'] = self.phase_file('cross_verification','verification_results.json')
        elif self.mode == 'live':
            self.live_verify()
        n = len(self.work.get('verification_results', []))
        return 'evidence_decision', 'verification_records_ready', len(self.work.get('fact_candidates', [])), n

    def can_search(self, state):
        if self.mode != 'live':
            return False, 'mode_reuses_existing_evidence'
        if state['search_round'] >= state['max_search_rounds']:
            return False, 'search_round_cap'
        if self.budget.counts['newsapi_ai'] >= LIMITS['newsapi_ai'] or self.work.get('remaining',0)<1:
            return False, 'budget_or_free_quota_exhausted'
        if self.work.get('search_stopped'):
            return False, self.work['search_stopped']
        if not self.work.get('policy'):
            return False, 'content_processing_permission_unavailable'
        return True, 'evidence_gap_search_allowed'

    def evidence_decision(self, state):
        verified = self.work.get('verification_results', [])
        if any(x['verification_status']=='CORROBORATED' for x in verified):
            return 'synthesis', 'corroborated_evidence_available', len(verified), len(verified)
        allowed, reason = self.can_search(state)
        return ('additional' if allowed else 'synthesis', reason, len(verified), len(verified))

    def additional(self, state):
        n = self.live_expand()
        return ('content_validation' if n else 'synthesis',
                'new_eligible_candidates' if n else self.work.get('search_stopped','no_new_evidence'), 1, n)

    def synthesis(self, state):
        if self.mode == 'synthetic':
            from workflows.agent_tools import synthetic_exchange
            if not state['generation_retry_count']:
                cards, plan, result = synthetic_exchange(self.client, self.budget)
                self.work.update(cards=cards, synthetic_plan=plan, function_result=result)
            else:
                cards = self.work['cards']
                plan = None
            payload = {'event_id':'fixture-workshop','event_title':'가상 공방 회동'}
            news, validation = synthesize(payload, cards, plan,
                engine='A_openai_structured_planner' if plan else 'C_template')
        else:
            event = self.work['event']
            payload = self.work.get('synthesis_input') or {'event_id':event['event_id'],
                'event_title':event['representative_title']}
            policies = {m['article_id']:m.get('phase07_permissions',{}) for m in self.work.get('article_metadata',[])}
            selected, _, groups, cards, _ = prepare(payload,self.work.get('relations',[]),policies)
            self.work.update(selected_evidence=selected, cards=cards)
            news, validation = generate_news(payload,cards)
        self.work.update(draft=news.model_dump(), validation=validation)
        return 'output_validation', 'generation_uses_selected_evidence', len(cards), len(news.citations)

    def output_validation(self, state):
        draft = self.work['draft']
        validation = self.work['validation']
        if not draft['generation_level']:
            return 'final', 'insufficient_evidence', 0, 0
        citations = draft['citations']
        required = {'title'} | {f'body-{i}' for i,_ in enumerate((draft['neutral_news_body'] or draft['neutral_brief'] or '').splitlines(),1)}
        valid = validation['rule_validation_passed'] and {c['generated_sentence_id'] for c in citations} == required
        valid = valid and all(c['supporting_evidence_ids'] and c['supporting_statement_ids'] for c in citations)
        if self.mode != 'synthetic' and valid:
            known = {(r['statement_id'],r['evidence_id'],r['article_id'],r['source_url'],r['origin_id'])
                     for r in self.work['relations'] if r['context_reviewed'] and r['source_metadata_verified']
                     and r['relation'] in ('supports','contradicts')}
            valid = all(any((sid,eid,aid,url,origin) in known for sid in c['supporting_statement_ids'])
                        for c in citations for eid,aid,url,origin in zip(c['supporting_evidence_ids'],
                        c['source_article_ids'],c['source_urls'],c['source_origin']))
        validation['graph_citation_passed'] = bool(valid)
        if valid:
            output = NeutralNews.model_validate(draft).model_dump()
            statuses = {v['statement_id']:v['attribution_status']
                        for v in self.work.get('verification_results', [])}
            for citation in output['citations']:
                citation['attribution_status_by_statement'] = {
                    sid: statuses.get(sid, 'synthetic_fixture' if self.mode == 'synthetic' else 'unknown')
                    for sid in citation['supporting_statement_ids']
                }
            self.work['news'] = output
            return 'final', 'rule_and_citation_checks_passed', len(citations), len(citations)
        return ('synthesis' if state['generation_retry_count']<state['max_generation_retries'] else 'final',
                'citation_or_generation_validation_failure', len(citations), 0)

    def final(self, state):
        return 'end', 'preview_ready' if self.work.get('news') else 'limited_output', 1, int(bool(self.work.get('news')))

    def provider(self, kind, params):
        from dotenv import dotenv_values
        from tools.newsapi_ai_client import NewsApiAiClient
        import requests
        key = dotenv_values(self.root/'.env').get('NEWSAPI_AI_KEY')
        if not key or self.work.get('search_stopped') == 'provider_http_or_response_error' or (kind != 'usage' and self.work.get('search_stopped')):
            return {}
        if kind != 'usage' and self.work.get('remaining',0)<1:
            return {}
        try:
            self.budget.reserve('newsapi_ai')
        except RuntimeError:
            self.work['search_stopped'] = 'budget_or_free_quota_exhausted'
            self.work.setdefault('provider_errors', []).append({
                'kind':kind, 'type':'budget_exhausted', 'http_status':None})
            return {}
        if kind != 'usage':
            self.work['remaining'] -= 1
        try:
            if kind == 'details':
                response = requests.post('https://eventregistry.org/api/v1/article/getArticle',
                    json=params | {'apiKey':key}, timeout=(8,35), allow_redirects=False)
            else:
                response = NewsApiAiClient(key).request(kind, params)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data,dict) or not data or data.get('error'):
                raise ValueError('provider_response_error')
            return data
        except (requests.RequestException, ValueError) as exc:
            self.work['search_stopped'] = 'provider_http_or_response_error'
            self.work.setdefault('provider_errors', []).append({
                'kind':kind, 'type':type(exc).__name__,
                'http_status':getattr(getattr(exc,'response',None),'status_code',None)})
            return {}

    def live_collection(self):
        from tools.latest_news_collector import LatestNewsCollector, deduplicate
        from tools.rss_collector import OfficialCollector
        from tools.newsapi_ai_client import NewsApiAiClient
        import tempfile
        import shutil
        now = datetime.now(timezone.utc)
        self.work['as_of'] = now
        # Use a run-local scratch root because the original collector writes date-keyed checkpoints.
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            (scratch/'configs').mkdir()
            shutil.copyfile(self.root/'configs/media_sources_v2.json', scratch/'configs/media_sources_v2.json')
            collector = LatestNewsCollector(scratch, as_of=now)
            sources = [s for s in collector.sources if s.get('feed_urls')]
            with ThreadPoolExecutor(max_workers=4) as executor:
                records = list(executor.map(lambda s: OfficialCollector().collect(s), sources))
            by_id = {s['source_id']:s for s in sources}
            rows = [collector.article(row, by_id[r['source_id']]) for r in records for row in r['rows']]
        self.work['rss_sources_attempted'] = len(sources)
        self.work['rss_http_results'] = [
            {'source_id':r['source_id'], 'article_rows':len(r['rows'])} for r in records]
        usage = self.provider('usage',{})
        available, used = usage.get('availableTokens'), usage.get('usedTokens')
        # The observed allocation matches the previously reviewed free evaluation allowance.
        self.work['remaining'] = max(0, available-used) if available == 2000 and isinstance(used,int) else 0
        self.work['quota_before'] = {'available':available,'used':used}
        previous = self.phase_file('framing_comparison','article_metadata.json')
        policy = next((x['phase07_permissions'] for x in previous if x.get('provider')=='newsapi_ai'), {})
        if policy.get('private_evaluation_conditions_satisfied'):
            self.work['policy'] = policy | {'external_api_permission':'unknown','display_permission':'unknown'}
        self.work['providers'] = {}
        if self.work.get('policy') and self.work['remaining']:
            params = NewsApiAiClient.articles_params((now-timedelta(days=7)).date().isoformat(),
                      now.date().isoformat(), count=60)
            params['articlesArticleBodyLen'] = 0
            data = self.provider('articles',params)
            rows.extend(self.ingest(data, include_bodies=False))
        eligible = [r for r in rows if r and r.published_at and r.date_verified
                    and now-timedelta(days=7)<=r.published_at<=now
                    and r.relevance_status.startswith('matched')]
        return [r.model_dump(mode='json',exclude=None if
                    self.work.get('retain_permitted_rss') and r.collection_method!='newsapi_ai'
                    and r.storage_permission=='allowed' else {'description','available_excerpt'})
                for r in deduplicate(eligible)]

    def ingest(self, data, include_bodies):
        import hashlib
        from schemas.news_article import NewsArticle
        from tools.latest_news_collector import metadata_canonical, is_relevant
        from tools.cross_verification_evidence import article_record
        settings = read(self.root/'configs/media_sources_v2.json')['collection']
        result = []
        for article in data.get('articles',{}).get('results',[]):
            title = article.get('title') or ''
            url = metadata_canonical(article.get('url',''))
            if not url or not title or not is_relevant(title,settings):
                continue
            source = article.get('source') or {}
            country = (source.get('location') or {}).get('country') or {}
            label = country.get('label') if isinstance(country,dict) else None
            if isinstance(label,dict):
                label = label.get('eng')
            stamp = article.get('dateTimePub') or article.get('dateTime')
            try:
                when = datetime.fromisoformat(stamp.replace('Z','+00:00'))
            except (ValueError,AttributeError):
                continue
            now = self.work['as_of']
            if not when.tzinfo or not now-timedelta(days=7)<=when<=now:
                continue
            sid = 'agent_'+hashlib.sha256(url.encode()).hexdigest()[:20]
            domain = source.get('uri') or url.split('/')[2]
            name = source.get('title') or domain
            meta = {'article_id':sid,'provider_article_id':str(article.get('uri') or ''),
                    'title':title,'url':article['url'],'published_at':when.isoformat(),
                    'media_name':name,'media_domain':domain,'source_country':label,
                    'phase07_permissions':self.work['policy']}
            if not meta['provider_article_id']:
                continue
            self.work['providers'][url] = meta
            result.append(NewsArticle(article_id=sid,source_id=domain,source_name=name,
                source_country=label or 'Unknown',source_type='news_api_publisher',title=title,
                url=article['url'],canonical_url=url,published_at=when,collected_at=now,
                date_verified=True,relevance_status='matched_provider_title_rule',
                collection_method='newsapi_ai',date_basis='provider_timestamp_only'))
            if include_bodies:
                bodies = self.work.setdefault('bodies',{})
                if not any(x['meta']['url']==meta['url'] for x in bodies.values()):
                    item=article_record(meta,article)
                    if item['eligible']:
                        bodies[sid]=item
        return result

    def live_discovery(self, rows):
        from schemas.news_article import NewsArticle
        from agents.event_clustering import similarity_matrices,cluster_labels,make_events
        from agents.event_ranking import rank_events,select_top_events
        if len(rows)<2:
            return []
        os.environ['HF_HUB_OFFLINE']='1'
        self.work['normalized_articles']=rows
        articles = [NewsArticle.model_validate(x) for x in rows]
        _, _, combined, _, _, _ = similarity_matrices(articles,self.root/'.venv/models/all-MiniLM-L6-v2')
        threshold = read(self.root/'configs/event_discovery.json')['selected_threshold']
        events = make_events(articles,cluster_labels(combined,threshold),combined,'live_local_minilm_guard')
        rankings = rank_events(events,articles,self.work['as_of'])
        self.work['ranked_events'] = rankings.to_dict('records')
        rows_by_id = {r['article_id']:r for r in rows}
        candidates = []
        for event in select_top_events(rankings,limit=len(events)):
            urls = [rows_by_id[i]['canonical_url'] for i in event['article_ids']]
            source_count = sum(url in self.work['providers'] for url in urls)
            if source_count or self.work.get('remaining',0):
                candidates.append(event | {'provider_article_count':source_count,'member_urls':urls})
        return sorted(candidates,key=lambda x:(bool(x['provider_article_count']),x['ranking_score']),reverse=True)

    def live_retrieve(self):
        from tools.cross_verification_evidence import unpack_details,article_record
        meta = [self.work['providers'][u] for u in self.work['event']['member_urls'] if u in self.work['providers']]
        self.work.update(article_metadata=meta,bodies={})
        if not meta:
            return
        data = unpack_details(self.provider('details',{'articleUri':[m['provider_article_id'] for m in meta],
            'resultType':'info','infoArticleBodyLen':-1,'includeArticleAuthors':True,
            'includeSourceLocation':True}))
        for m in meta:
            if m['provider_article_id'] in data:
                self.work['bodies'][m['article_id']] = article_record(m,data[m['provider_article_id']])

    def model(self):
        if 'model' not in self.work:
            from sentence_transformers import SentenceTransformer
            self.work['model']=SentenceTransformer(str(self.root/'.venv/models/all-MiniLM-L6-v2'),
                                                  local_files_only=True,device='cpu',trust_remote_code=False)
        return self.work['model']

    def live_validate(self):
        from tools.cross_verification_evidence import origin_review
        bodies = self.work.get('bodies',{})
        usable = [item for item in bodies.values() if item['eligible']]
        self.work['content_validation_results']=[{'article_id':i,'eligible':x['eligible'],
            'word_count':x['quality']['word_count']} for i,x in bodies.items()]
        self.work['origins']=origin_review(usable,self.model())[0] if usable else []
        self.work['article_metadata']=[x['meta'] for x in bodies.values()]
        return len(usable)

    def live_analysis(self):
        from agents.content_framing_analysis import analyze_local
        output = [analyze_local(x['meta'],x['text'],self.work['event'],x['meta']['phase07_permissions'],utc())
                  for x in self.work['bodies'].values() if x['eligible']]
        self.work['article_analyses']=output
        for kind,key in [('fact_candidate','fact_candidates'),('claim','claim_candidates'),('interpretation','interpretations')]:
            self.work[key]=[s.model_dump() for a in output for s in a.statements if s.statement_type==kind]

    def live_verify(self):
        from agents.statement_verification import normalize_inputs,hydrate,evaluate,classify,make_clusters
        from agents.content_framing_analysis import sentences
        from tools.cross_verification_evidence import SentenceRetriever
        from schemas.cross_verification import EvidenceRelation
        usable=[x for x in self.work['bodies'].values() if x['eligible']]
        origins={o['article_id']:o for o in self.work['origins']}
        retriever=SentenceRetriever(usable,self.model())
        baselines=normalize_inputs(self.work['fact_candidates']+self.work['claim_candidates'])
        grouped=defaultdict(list)
        for s in baselines:
            own=self.work['bodies'][s.source_article_ids[0]]
            spans=sentences(own['text'])
            index=s.original_locator['sentence_index']
            if index>=len(spans):
                continue
            hydrate(s,spans[index][2],own['version']['content_version_status'])
            for c in retriever.retrieve(s):
                m=c['item']['meta']
                origin=origins[m['article_id']]
                rel,reason,checks=evaluate(s,c['text'],c['context_text'])
                grouped[s.statement_id].append(EvidenceRelation(statement_id=s.statement_id,
                    article_id=m['article_id'],source_url=m['url'],evidence_id=f"{m['article_id']}:live:{c['index']}",
                    origin_id=origin['origin_id'],origin_identity_confirmed=origin['origin_identity_confirmed'],
                    relation=rel,semantic_support_status='context_checked_tuple_rule',
                    retrieval_similarity=c['semantic_similarity'],tfidf_similarity=c['tfidf_similarity'],
                    checks=checks,sentence_index=c['index'],start_char=c['start'],end_char=c['end'],
                    context_sentence_indices=c['context_indices'],context_reviewed=True,
                    source_metadata_verified=True,reason=reason))
        results=[classify(s,grouped[s.statement_id]).model_dump() for s in baselines]
        groups=make_clusters(baselines)
        cluster={sid:g['cluster_id'] for g in groups for sid in g['statement_ids']}
        buckets={key:[] for key in BUCKETS}
        names={value:key for key,value in BUCKETS.items()}
        for s,v in zip(baselines,results):
            refs=grouped[s.statement_id]
            buckets[names[v['verification_status']]].append({'statement':s.model_dump(),'verification':v,
                'identified_supporting_origins':sorted({r.origin_id for r in refs if r.relation=='supports' and r.origin_identity_confirmed}),
                'statement_cluster_id':cluster[s.statement_id]})
        event=self.work['event']
        self.work.update(relations=[r.model_dump() for rows in grouped.values() for r in rows],
            normalized_statements=[s.model_dump() for s in baselines],verification_results=results,
            synthesis_input={'event_id':event['event_id'],'event_title':event['representative_title'],
                **buckets,'framing_comparison':self.work['framing_comparison'],
                'synthesis_constraints':{'external_LLM_transmission_allowed':False,'public_display_permission':'unknown'}})

    def live_expand(self):
        import re
        from agents.event_expansion import expanded_elements
        from tools.newsapi_ai_client import NewsApiAiClient
        from tools.content_independence import wire_origin,author_names
        event=self.work['event']
        title=event['representative_title']
        facets=expanded_elements(title)
        names=sorted(facets['actors'] or facets['places'])
        if not names:
            names=[w for w in re.findall(r'[A-Za-z]+',title) if len(w)>4][:3]
        if not names:
            self.work['search_stopped']='no_event_query_anchors'
            return 0
        now=self.work['as_of']
        known=self.work.setdefault('bodies',{})
        ids=set(known)
        params=NewsApiAiClient.articles_params((now-timedelta(days=7)).date().isoformat(),
                                               now.date().isoformat(),count=10,keywords=names[:3])
        params.update(keywordOper='and',keywordLoc='title')
        known_publishers={m['media_domain'] for m in self.work.get('article_metadata',[]) if m.get('media_domain')}
        if known_publishers:
            params['ignoreSourceUri']=sorted(known_publishers)
        data=self.provider('articles',params)
        # Check action overlap and suppress known wire repetitions before rerunning analysis.
        wires={x.get('wire_origin') for x in self.work.get('origins',[]) if x.get('wire_origin')}
        captured=[]
        for article in data.get('articles',{}).get('results',[]):
            candidate=expanded_elements(article.get('title',''))
            if not facets['actions'] or not (facets['actions'] & candidate['actions']):
                continue
            wire,_=wire_origin(author_names(article.get('authors')),article.get('body') or '',article.get('url',''))
            if wire and wire in wires:
                continue
            captured.append(article)
        self.ingest({'articles':{'results':captured}}, include_bodies=True)
        added=len(set(known)-ids)
        if not added:
            self.work.setdefault('search_stopped','no_new_eligible_or_nonduplicate_evidence')
        return added
