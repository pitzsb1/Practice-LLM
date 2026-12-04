"""Private Phase08 evaluation with bounded search, transient text and conservative verdicts."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
from collections import Counter,defaultdict
import json,time,re,os,hashlib
import numpy as np
import pandas as pd
from dotenv import dotenv_values
from agents.statement_verification import normalize_inputs,hydrate,facets,make_clusters,evaluate,explicit_attribution,classify,search_decision,PEOPLE
from agents.content_framing_analysis import sentences,permission_satisfied
from tools.cross_verification_evidence import CrossEvidenceClient,unpack_details,article_record,origin_review,SentenceRetriever
from tools.newsapi_ai_client import NewsApiAiClient
from tools.news_search import canonical_url
from schemas.cross_verification import NormalizedStatement,EvidenceRelation,VerificationResult

STATUSES=['CORROBORATED','SINGLE_SOURCE_SUPPORTED','ATTRIBUTED_CLAIM','CONFLICTING','INSUFFICIENT_EVIDENCE','UNSUPPORTED']

class CrossVerificationPipeline:
    def __init__(self,root):
        self.root=Path(root);self.started=time.perf_counter();self.now=datetime.now(timezone.utc);self.day=self.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        self.out=self.root/'data/processed/cross_verification'/self.day;self.eval=self.root/'outputs/evaluation/cross_verification'/self.day
        for p in [self.out,self.eval]:p.mkdir(parents=True,exist_ok=True)
        self.logpath=self.root/'outputs/logs'/f'cross_verification_{self.day}.json';self.log=json.loads(self.logpath.read_text()) if self.logpath.exists() else {'run_date':self.day,'started_at':self.now.isoformat(),'requests':[],'errors':[],'search_rounds':[],'openai_calls':0,'gnews_calls':0,'tavily_calls':0,'automatic_retries':False,'evaluation_scope':'private_API_and_pipeline_evaluation_only'}
        self.replay=self.log.get('completed',False);self.keys=dotenv_values(self.root/'.env');self.client=CrossEvidenceClient(self.keys.get('NEWSAPI_AI_KEY'),self.log,self.checkpoint)
        self.base=self.root/'data/processed/framing_comparison/2026-11-30';self.parents=json.loads((self.base/'fact_candidates.json').read_text())+json.loads((self.base/'attributed_claims.json').read_text());self.metadata=json.loads((self.base/'article_metadata.json').read_text());self.events=json.loads((self.base/'selected_events.json').read_text());self.prior_validation=pd.read_csv(self.base/'content_validation.csv').set_index('article_id').to_dict('index')
        self.statements=[];self.clusters=[];self.contents=[];self.origins=[];self.pairs=[];self.mapping=[];self.attributions=[];self.conflicts=[];self.results=[];self.before=[];self.search_comparison=[]
        if self.replay:
            self.statements=[NormalizedStatement.model_validate(x) for x in self.read('normalized_statements.json')];self.clusters=self.read('statement_clusters.json');self.origins=self.read('source_origins.json')['articles'];self.mapping=[EvidenceRelation.model_validate(x) for x in self.read('statement_evidence_mapping.json')];self.attributions=self.read('claim_attribution_results.json');self.conflicts=self.read('conflict_candidates.json');self.results=[VerificationResult.model_validate(x) for x in self.read('verification_results.json')]
            before_path=self.eval/'verification_before_after.csv'
            if before_path.exists():
                self.before=[{'statement_id':x['statement_id'],'verification_status':x['before'],'supporting_article_count':x['before_supporting_articles']} for x in pd.read_csv(before_path).to_dict('records')]
    def scrub(self,x):
        if isinstance(x,dict):return {k:self.scrub(v) for k,v in x.items() if k.lower() not in ['apikey','api_key','authorization','body','body_text','source_text','raw_response','quote_text']}
        if isinstance(x,list):return [self.scrub(v) for v in x]
        if isinstance(x,str):
            for key in self.keys.values():
                if key and len(key)>12:x=x.replace(key,'[REDACTED]')
        return x
    def save(self,path,data):Path(path).write_text(json.dumps(self.scrub(data),ensure_ascii=False,indent=2,default=str)+'\n')
    def read(self,name):return json.loads((self.out/name).read_text())
    def csv(self,path,data):pd.DataFrame(data).to_csv(path,index=False,encoding='utf-8-sig')
    def checkpoint(self):self.save(self.logpath,self.log)
    def load(self):
        return {'event':self.events[0]['representative_title'],'input_fact_patterns':sum(x['statement_type']=='fact_candidate' for x in self.parents),'input_claim_patterns':sum(x['statement_type']=='claim' for x in self.parents),'local_engine':'MiniLM+TFIDF retrieval and explicit tuple rules, not NLI/LLM','local_NLI_or_generative_model':'none in project or inspected HuggingFace cache','source_text_saved':False,'cache_replay':self.replay}
    def normalize(self):
        if not self.replay:self.statements=normalize_inputs(self.parents)
        self.save(self.out/'normalized_statements.json',[s.model_dump() for s in self.statements]);return {'input_parent_statements':len(self.parents),'atomic_action_records':len(self.statements),'complete_role_tuples':sum(s.role_complete for s in self.statements),'unknown_negation':sum(s.negation is None for s in self.statements)}
    def cluster(self):
        if not self.replay:self.clusters=make_clusters(self.statements)
        self.save(self.out/'statement_clusters.json',self.clusters);return {'clusters':len(self.clusters),'duplicate_atomic_records':len(self.statements)-len(self.clusters),'criteria':'exact resolved facets only; uncertain roles or conditions kept separate; semantic similarity is retrieval only'}
    def acquire(self):
        if self.replay:return {'status':'derived_cache_only','original_reacquired':self.log.get('initial_articles',0),'new_requests':0}
        self.client.request('usage',{},'phase08_usage_before')
        eligible=[m for m in self.metadata if permission_satisfied(m['phase07_permissions'],'temporary_processing_permission')]
        data=self.client.request('details',{'articleUri':[m['provider_article_id'] for m in eligible],'resultType':'info','infoArticleBodyLen':-1,'includeArticleAuthors':True,'includeSourceLocation':True,'includeArticleOriginalArticle':True},'phase08_batch_details')
        articles=unpack_details(data)
        for meta in eligible:
            a=articles.get(str(meta['provider_article_id']))
            if not a:continue
            item=article_record(meta,a,self.prior_validation[meta['article_id']]['word_count']);item['phase']='original';self.contents.append(item)
        byid={x['meta']['article_id']:x for x in self.contents}
        self.versions=[x['version']|{'article_id':x['meta']['article_id']} for x in self.contents]
        for s in self.statements:
            item=byid.get(s.source_article_ids[0])
            if not item or not item['eligible']:continue
            spans=sentences(item['text']);idx=s.original_locator['sentence_index']
            if idx<len(spans):
                start,end,text=spans[idx];s.original_locator['phase08_span_start']=start;s.original_locator['phase08_span_end']=end;s.original_locator['prior_offset_structure_matches']=start==s.original_locator['start_char'] and end==s.original_locator['end_char']
                hydrate(s,text,item['version']['content_version_status'])
        self.log.update(initial_articles=len(self.contents),version_equality='not_provable_without_previous_text_snapshot');self.checkpoint();self.normalize_persist()
        return {'reacquired':len(self.contents),'quality_eligible':sum(x['eligible'] for x in self.contents),'version_changed_signals':sum(x['version']['content_version_status'].startswith('change') for x in self.contents),'bitwise_same_content_confirmed':0,'hydrated_complete_tuples':sum(s.role_complete for s in self.statements)}
    def normalize_persist(self):
        self.save(self.out/'normalized_statements.json',[s.model_dump() for s in self.statements]);self.clusters=make_clusters(self.statements);self.save(self.out/'statement_clusters.json',self.clusters)
    def origin_analysis(self):
        if self.replay:return self.origin_summary()
        if not hasattr(self,'model'):
            os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
            from sentence_transformers import SentenceTransformer
            self.model=SentenceTransformer(str(self.root/'.venv/models/all-MiniLM-L6-v2'),device='cpu',local_files_only=True,trust_remote_code=False)
        usable=[x for x in self.contents if x['eligible']];self.origins,self.pairs,self.tfidf,self.semantic=origin_review(usable,self.model)
        # Same named speaker alone is NOT proof of the same official announcement.
        for origin,item in zip(self.origins,usable):
            origin['observed_quoted_subjects']=sorted({a['subject'] for _,_,sentence in sentences(item['text']) if (a:=explicit_attribution(sentence))['subject']})
        self.save(self.out/'source_origins.json',{'articles':self.origins,'same_report_pairs':self.pairs,'versions':getattr(self,'versions',[]),'confirmed_independent_origin_count':0,'same_speaker_does_not_establish_same_primary_document':True})
        return self.origin_summary()
    def origin_summary(self):
        return pd.DataFrame([{'origin_status':status,'article_count':sum(x['origin_status']==status for x in self.origins)} for status in ['confirmed_shared_origin','probable_shared_origin','confirmed_independent_origin','shared_primary_source','independence_unknown']])
    def retrieve(self):
        if self.replay:return {'stored_evidence_links':len(self.mapping),'cache_only':True}
        self.retriever=SentenceRetriever([x for x in self.contents if x['eligible']],self.model);self.candidate_sets={s.statement_id:self.retriever.retrieve(s) for s in self.statements}
        return {'atomic_records':len(self.statements),'source_sentences':len(self.retriever.candidates),'candidate_links':sum(len(x) for x in self.candidate_sets.values()),'no_similarity_entailment_assumption':True}
    def evaluate(self):
        if self.replay:return self.relation_summary()
        origins={x['article_id']:x for x in self.origins};self.mapping=[]
        for statement in self.statements:
            for candidate in self.candidate_sets.get(statement.statement_id,[]):
                meta=candidate['item']['meta'];origin=origins[meta['article_id']];relation,reason,checks=evaluate(statement,candidate['text'],candidate.get('context_text',[]))
                eid=f"{meta['article_id']}:phase08:sentence:{candidate['index']}"
                self.mapping.append(EvidenceRelation(statement_id=statement.statement_id,article_id=meta['article_id'],evidence_id=eid,source_url=meta['url'],origin_id=origin['origin_id'],origin_identity_confirmed=origin['origin_identity_confirmed'],independent_origin_confirmed=False,relation=relation,semantic_support_status='limited_explicit_tuple_rule_only' if relation in ['supports','contradicts'] else 'not_semantically_established',retrieval_similarity=candidate['semantic_similarity'],tfidf_similarity=candidate['tfidf_similarity'],checks=checks,sentence_index=candidate['index'],start_char=candidate['start'],end_char=candidate['end'],context_sentence_indices=candidate['context_indices'],context_reviewed=True,source_metadata_verified=True,reason=reason))
        self.save(self.out/'statement_evidence_mapping.json',[x.model_dump() for x in self.mapping]);return self.relation_summary()
    def relation_summary(self):return pd.DataFrame([{'relation':t,'evidence_links':sum(x.relation==t for x in self.mapping)} for t in ['supports','contradicts','partially_supports','unrelated','uncertain']])
    def attribution(self):
        if self.replay:return pd.DataFrame(self.attributions)
        byid={x['meta']['article_id']:x for x in self.contents};parent_map={x['statement_id']:x for x in self.parents};self.attributions=[]
        for parent in [x for x in self.parents if x['statement_type']=='claim']:
            item=byid.get(parent['article_id']);idx=parent['evidence_locator']['sentence_index'];found={'subject':None,'status':'unknown'};complete=False
            if item and item['eligible']:
                spans=sentences(item['text'])
                if idx<len(spans):
                    text=spans[idx][2];found=explicit_attribution(text,spans[idx-1][2] if idx else None)
                    complete=any(s.role_complete and s.action in ['meeting'] and s.time for s in self.statements if s.parent_statement_id==parent['statement_id'])
            self.attributions.append({'parent_statement_id':parent['statement_id'],'article_id':parent['article_id'],'attributed_to':found['subject'],'attribution_status':found['status'],'speaker_identified':bool(found['subject']),'proposition_content_confirmed':bool(found['subject'] and complete),'reported_speech_truth_independently_verified':False,'source_url':parent['source_url'],'evidence_id':parent['evidence_id'],'limitation':'Explicit same-sentence attribution only; no pronoun or institution guessing; identifying speaker does not verify content.'})
        self.save(self.out/'claim_attribution_results.json',self.attributions);return pd.DataFrame(self.attributions)
    def conflicts_detect(self):
        if self.replay:return {'conflict_candidates':len(self.conflicts)}
        self.conflicts=[]
        for i,a in enumerate(self.statements):
            if not(a.role_complete and a.time):continue
            for b in self.statements[i+1:]:
                if a.source_article_ids==b.source_article_ids:continue
                same=(a.event_id,a.subject,a.action,a.object,a.time,a.location)==(b.event_id,b.subject,b.action,b.object,b.time,b.location)
                if same and a.modality==b.modality and a.negation is not None and b.negation is not None and a.negation!=b.negation:self.conflicts.append({'statement_ids':[a.statement_id,b.statement_id],'type':'explicit_negation_difference','status':'conflict_candidate','confirmed_substantive_conflict':False,'reason':'Same explicit tuple/time but contextual and source-version review still required'})
        self.save(self.out/'conflict_candidates.json',self.conflicts);return {'conflict_candidates':len(self.conflicts),'confirmed_conflicts':0,'numeric_date_responsibility_conflicts':'not inferred from unbound numbers, differing dates or emphasis'}
    def classify(self):
        grouped=defaultdict(list)
        for row in self.mapping:grouped[row.statement_id].append(row)
        attribution={x['parent_statement_id']:x for x in self.attributions}
        self.results=[classify(s,grouped[s.statement_id],attribution.get(s.parent_statement_id)) for s in self.statements]
        return self.result_summary()
    def result_summary(self):return pd.DataFrame([{'verification_status':t,'statement_count':sum(x.verification_status==t for x in self.results)} for t in STATUSES])
    def expand_search(self):
        if self.replay:return {'rounds':len(self.log['search_rounds']),'new_requests':0,'cache_reused':True}
        self.classify();self.before=[x.model_dump() for x in self.results];event=self.events[0]
        known_before=len(self.origins);statements_before=len({x.statement_id for x in self.mapping});dates=[m['published_at'][:10] for m in self.metadata];start=(datetime.fromisoformat(min(dates))-timedelta(days=1)).date().isoformat();end=min(self.now.date().isoformat(),(datetime.fromisoformat(max(dates))+timedelta(days=1)).date().isoformat())
        names=[name for name,pat in PEOPLE.items() if re.search(pat,event['representative_title'],re.I)]
        for round_no in [1,2]:
            decision=search_decision(self.results,round_no-1,0)
            if not decision['should_search']:break
            params=NewsApiAiClient.articles_params(start,end,count=10,keywords=names);params.update(keywordOper='and',keywordLoc='title' if round_no==1 else 'body')
            if round_no==1:params['sourceLocationUri']='http://en.wikipedia.org/wiki/Israel'
            else:params['keyword']=names+['office'];params['dataType']=['news','pr']
            params['ignoreSourceUri']=list({m['media_domain'] for m in self.metadata if m.get('media_domain')}|{'apnews.com','theguardian.com'})
            response=self.client.request('search',params,'phase08_search_round_'+str(round_no));returned=(response or {}).get('articles',{}).get('results',[])
            existing={canonical_url(x['meta']['url']) for x in self.contents};added=[];discarded=[]
            for article in returned:
                url=canonical_url(article.get('url',''))
                if not url or url in existing:discarded.append({'reason':'duplicate_or_invalid_url'});continue
                pub=article.get('dateTimePub') or article.get('dateTime');country=None;loc=(article.get('source') or {}).get('location') or {};nation=loc.get('country') or (loc if loc.get('type')=='country' else {});label=nation.get('label') if isinstance(nation,dict) else None
                if isinstance(label,dict):country=label.get('eng')
                elif isinstance(label,str):country=label
                policy=dict(self.metadata[0]['phase07_permissions'])
                meta={'article_id':'api_'+hashlib.sha256(url.encode()).hexdigest()[:24],'provider_article_id':article.get('uri'),'title':article.get('title') or '', 'url':article.get('url'),'published_at':pub,'media_name':(article.get('source') or {}).get('title') or (article.get('source') or {}).get('uri'),'media_domain':(article.get('source') or {}).get('uri'),'source_country':country,'phase07_permissions':policy,'selected_event_id':event['event_id']}
                item=article_record(meta,article);item['phase']='search_round_'+str(round_no)
                item['event_title_match']=all(re.search(PEOPLE[name],meta['title'],re.I) for name in names)
                if not item['event_title_match']:item['eligible']=False;discarded.append({'article_id':meta['article_id'],'reason':'event_named_actors_not_in_title; related_link_mixture_not_accepted'})
                if re.search(r'/opinion|/analysis| - analysis$',url+' '+meta['title'],re.I):item['eligible']=False;discarded.append({'article_id':meta['article_id'],'reason':'opinion_or_analysis_not_general_event_evidence'})
                self.contents.append(item);self.versions.append(item['version']|{'article_id':meta['article_id']});added.append(meta['article_id']);existing.add(url)
            self.log['search_rounds'].append({'round':round_no,'query_basis':'observed event named actors, publication range, unresolved parent statements; no user event input','decision':decision,'returned_articles':len(returned),'new_article_ids':added,'discarded':discarded,'new_confirmed_independent_origins':0})
            if response is None:break
            self.origin_analysis();self.retrieve();self.evaluate();self.attribution();self.conflicts_detect();self.classify()
            self.search_comparison.append({'round':round_no,'new_articles':len(added),'eligible_total':sum(x['eligible'] for x in self.contents),'confirmed_independent_origins':0,'supported_statements':sum(x.supporting_article_count>0 for x in self.results),'corroborated':sum(x.verification_status=='CORROBORATED' for x in self.results),'stop_condition':'max_two_rounds' if round_no==2 else 'continue_if_no_new_independent_origin'})
            self.checkpoint()
        self.log['search_stop_reason']='at_most_two_event_level_rounds_completed; no unlimited per-statement searches';self.checkpoint();return pd.DataFrame(self.search_comparison)
    def final(self):
        self.classify();self.save(self.out/'verification_results.json',[x.model_dump() for x in self.results]);return self.result_summary()
    def synthesis_input(self):
        keys={'CORROBORATED':'corroborated_information','SINGLE_SOURCE_SUPPORTED':'single_source_information','ATTRIBUTED_CLAIM':'attributed_claims','CONFLICTING':'conflicting_information','INSUFFICIENT_EVIDENCE':'insufficient_evidence_information','UNSUPPORTED':'unsupported_information'};items={name:[] for name in keys.values()};byid={x.statement_id:x for x in self.statements}
        for result in self.results:
            items[keys[result.verification_status]].append({'statement':byid[result.statement_id].model_dump(),'verification':result.model_dump(),'identified_supporting_origins':sorted({e.origin_id for e in self.mapping if e.statement_id==result.statement_id and e.relation=='supports' and e.origin_identity_confirmed and e.context_reviewed and e.source_metadata_verified}),'presentation_constraint':'do_not_assert_as_fact' if result.verification_status in ['INSUFFICIENT_EVIDENCE','UNSUPPORTED','CONFLICTING'] else 'preserve_source_attribution_and_rule_limits'})
        data={'event_id':self.events[0]['event_id'],'event_title':self.events[0]['representative_title'],'statement_clusters':self.clusters,**items,'source_independence_summary':{'confirmed_independent_origins':0,'articles_by_status':dict(Counter(x['origin_status'] for x in self.origins)),'same_wire_republications_not_independent':True},'evidence_references':[{'statement_id':x.statement_id,'article_id':x.article_id,'source_url':x.source_url,'evidence_id':x.evidence_id,'relation':x.relation,'origin_id':x.origin_id} for x in self.mapping],'framing_comparison':json.loads((self.base/'event_framing_comparisons.json').read_text()),'synthesis_constraints':{'unqualified_fact_statuses':['CORROBORATED'],'single_source_requires_attribution':True,'deduplicate_by_statement_cluster':True,'repetition_is_not_evidence_strength':True,'attributed_speech_not_content_truth':True,'insufficient_information_must_not_be_asserted':True,'no_raw_quotes_or_text_supplied':True,'external_LLM_transmission_allowed':False,'public_display_permission':'unknown','no_final_news_generated':True},'limitations':['Private local API/pipeline evaluation; not general research/publication clearance.','No local NLI/generative model. Explicit tuple rules and embedding search are not LLM inference.','Prior patterns are incomplete, source snapshots absent, cross-source independence unconfirmed.']}
        self.save(self.out/'neutral_synthesis_input.json',data);return {'schema_ready':True,'corroborated_count':len(items['corroborated_information']),'single_source_count':len(items['single_source_information']),'external_generation_ready':False,'final_news_generated':False}
    def plots(self):
        import matplotlib;os.environ['MPLCONFIGDIR']=str(self.root/'.venv/matplotlib');matplotlib.use('Agg');import matplotlib.pyplot as plt
        paths=[]
        def save(name):
            path=self.eval/(name+'.png');plt.tight_layout();plt.savefig(path,dpi=135);plt.close();paths.append(str(path.relative_to(self.root)))
        plt.figure(figsize=(9,5));plt.bar(['Publisher articles','Identified information sources','Confirmed independent origins'],[len(self.origins),len({x['origin_id'] for x in self.origins if x['origin_identity_confirmed']}),0]);plt.title('Source counts: publication diversity is not independence');plt.xticks(rotation=12);save('media_vs_independent_origins')
        statement_ids=[x.statement_id for x in self.statements];article_ids=sorted({x.article_id for x in self.mapping});matrix=np.zeros((len(statement_ids),len(article_ids)));lookup={'unrelated':0,'uncertain':1,'partially_supports':2,'supports':3,'contradicts':-1}
        for row in self.mapping:
            i=statement_ids.index(row.statement_id);j=article_ids.index(row.article_id);matrix[i,j]=max(matrix[i,j],lookup[row.relation]) if row.relation!='contradicts' else -1
        if matrix.size:
            fig,ax=plt.subplots(figsize=(11,10));im=ax.imshow(matrix,vmin=-1,vmax=3,aspect='auto',cmap='viridis');ax.set_xlabel('Article index');ax.set_ylabel('Atomic candidate index');ax.set_title('Evidence relations: -1 contradicts, 0 unrelated, 1 uncertain, 2 partial, 3 supports');fig.colorbar(im,ax=ax);save('statement_evidence_heatmap')
        plt.figure(figsize=(11,5));plt.bar(STATUSES,[sum(x.verification_status==t for x in self.results) for t in STATUSES]);plt.xticks(rotation=25,ha='right');plt.ylabel('Atomic records');plt.title('Verification states (not a factuality accuracy score)');save('verification_status_distribution')
        origin_ids=sorted({x.origin_id for x in self.mapping});counts=[len({x.statement_id for x in self.mapping if x.origin_id==o and x.relation=='supports'}) for o in origin_ids];plt.figure(figsize=(11,5));plt.bar(range(len(origin_ids)),counts);plt.xticks(range(len(origin_ids)),[x[:35] for x in origin_ids],rotation=30,ha='right');plt.ylabel('Strict tuple-supported records');plt.title('Identified/unknown source support; no independent-origin assumption');save('origin_statement_support')
        counts=Counter(x['attribution_status'] for x in self.attributions);plt.figure(figsize=(10,5));plt.bar(range(len(counts)),list(counts.values()));plt.xticks(range(len(counts)),list(counts),rotation=20,ha='right');plt.title('Explicit attribution in original six claim candidates');save('claim_attribution_results')
        before=self.before or [x.model_dump() for x in self.results];b=sum(x['supporting_article_count']>0 for x in before);a=sum(x.supporting_article_count>0 for x in self.results);plt.figure(figsize=(8,5));plt.bar(['Before search','After search'],[b,a]);plt.ylabel('Records with strict tuple support');plt.title('Search improvement; no target-driven status upgrades');save('search_before_after')
        return paths
    def finish(self):
        if not self.replay:self.client.request('usage',{},'phase08_usage_after')
        self.normalize_persist();self.final();self.synthesis_input()
        self.result_summary().to_csv(self.eval/'verification_summary.csv',index=False,encoding='utf-8-sig')
        self.csv(self.eval/'source_independence_comparison.csv',[{'articles':len(self.origins),'identified_origin_count':len({x['origin_id'] for x in self.origins if x['origin_identity_confirmed']}),'confirmed_independent_origin_count':0,'unknown_origin_articles':sum(not x['origin_identity_confirmed'] for x in self.origins)}])
        self.csv(self.eval/'evidence_coverage.csv',[x.model_dump() for x in self.results]);before={x['statement_id']:x for x in self.before}
        self.csv(self.eval/'verification_before_after.csv',[{'statement_id':x.statement_id,'before':before.get(x.statement_id,{}).get('verification_status','see_original_log'),'after':x.verification_status,'before_supporting_articles':before.get(x.statement_id,{}).get('supporting_article_count'),'after_supporting_articles':x.supporting_article_count,'new_independent_origins':0} for x in self.results])
        figures=self.plots();counts=Counter(x.verification_status for x in self.results)
        self.log.update(completed=True,input_parent_count=len(self.parents),normalized_atomic_count=len(self.statements),cluster_count=len(self.clusters),duplicate_atomic_count=len(self.statements)-len(self.clusters),evidence_connected_count=len({x.statement_id for x in self.mapping}),strict_tuple_supported_count=sum(x.supporting_article_count>0 for x in self.results),confirmed_independent_origins=0,attribution_confirmed_count=sum(x['speaker_identified'] for x in self.attributions),status_counts={t:counts[t] for t in STATUSES},evidence_relation_counts=dict(Counter(x.relation for x in self.mapping)),actual_http_seconds=round(sum(x.get('seconds',0) for x in self.log['requests']),3),processing_seconds=self.log.get('processing_seconds',round(time.perf_counter()-self.started,3)) if self.replay else round(time.perf_counter()-self.started,3),figures=figures,raw_source_text_stored=False,source_quotes_stored=False,NLI_or_generative_inference=False,external_article_transmissions=0,new_articles=max(self.log.get('new_articles',0),sum(x.get('phase')!='original' for x in self.contents)),additional_API_calls_in_cache_replay=0)
        self.checkpoint();self.contents.clear()
        if hasattr(self,'retriever'):self.retriever=None
        if hasattr(self,'candidate_sets'):self.candidate_sets.clear()
        return {'events':len(self.events),'normalized_records':len(self.statements),'statuses':self.log['status_counts'],'identified_independent_origins':0,'claim_speakers_identified':self.log['attribution_confirmed_count'],'newsapi_calls':len(self.log['requests']),'raw_memory_references_cleared':True,'phase09_schema_ready':True,'external_generation_ready':False}
