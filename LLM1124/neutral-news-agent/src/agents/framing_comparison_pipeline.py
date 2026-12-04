"""Phase 07: batch reacquisition -> RAM validation -> local engines -> derived comparisons."""
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from collections import Counter
import json,time,re,os
import numpy as np
import pandas as pd
import requests
from dotenv import dotenv_values
from tools.news_content_quality import assess
from tools.news_search import canonical_url
from tools.content_independence import analyze_independence,author_names
from agents.event_expansion import expanded_elements
from agents.content_framing_analysis import analyze_local,analyze_openai,analyze_restricted,route_engine,permission_satisfied,sentences
from agents.event_framing_comparison import compare_event
from schemas.framing_comparison import ArticleComparisonAnalysis


class FramingComparisonPipeline:
    def __init__(self,root):
        self.root=Path(root);self.started=time.perf_counter();self.now=datetime.now(timezone.utc);self.day=self.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        self.out=self.root/'data/processed/framing_comparison'/self.day;self.eval=self.root/'outputs/evaluation/framing_comparison'/self.day
        self.out.mkdir(parents=True,exist_ok=True);self.eval.mkdir(parents=True,exist_ok=True)
        self.logpath=self.root/'outputs/logs'/f'framing_comparison_{self.day}.json'
        self.log=json.loads(self.logpath.read_text()) if self.logpath.exists() else {'run_date':self.day,'started_at':self.now.isoformat(),'requests':[],'errors':[],'gnews_calls':0,'tavily_calls':0,'original_text_stored':False,'quotes_stored':False,'evaluation_scope':'private_local_API_and_pipeline_evaluation_not_general_research_or_publication'}
        self.replay=self.log.get('completed',False);self.keys=dotenv_values(self.root/'.env')
        self.base=self.root/'data/processed/news_api_experiment/2026-11-30';self.metadata=json.loads((self.base/'normalized_articles.json').read_text());self.events=json.loads((self.base/'discovered_events.json').read_text())
        self.contents=[];self.selected=[];self.targets=[];self.validation=[];self.analyses=[];self.independence=[];self.pairs=[];self.comparisons=[]
        if self.replay:
            self.targets=json.loads((self.out/'selected_events.json').read_text());self.selected=json.loads((self.out/'article_metadata.json').read_text());self.validation=self.read_csv(self.out/'content_validation.csv');self.independence=self.read_csv(self.out/'source_independence.csv');self.analyses=[ArticleComparisonAnalysis.model_validate(x) for x in json.loads((self.out/'article_framing_analyses.json').read_text())];self.comparisons=[compare_event(e,self.analyses,self.independence) for e in self.targets]
    @staticmethod
    def read_csv(path):
        try:return pd.read_csv(path).to_dict('records')
        except pd.errors.EmptyDataError:return []
    def scrub(self,value):
        if isinstance(value,dict):return {k:self.scrub(v) for k,v in value.items() if k.lower() not in ['apikey','api_key','authorization','x-api-key','body','body_text','raw_response','source_text','quote_text']}
        if isinstance(value,list):return [self.scrub(v) for v in value]
        if isinstance(value,str):
            for key in self.keys.values():
                if key and len(key)>12:value=value.replace(key,'[REDACTED]')
        return value
    def save(self,path,data):Path(path).write_text(json.dumps(self.scrub(data),ensure_ascii=False,indent=2,default=str)+'\n')
    def csv(self,path,rows):pd.DataFrame(rows).to_csv(path,index=False,encoding='utf-8-sig')
    def checkpoint(self):self.save(self.logpath,self.log)
    def call(self,kind,params,rid):
        old=next((x for x in self.log['requests'] if x['request_id']==rid),None)
        if old:return None # Never repeat a reserved/completed request just because RAM data was lost.
        if self.log.get('newsapi_stopped') or not self.keys.get('NEWSAPI_AI_KEY'):return None
        if sum(x['service']=='newsapi_ai' for x in self.log['requests'])>=10:return None
        if kind!='usage' and self.log.get('remaining_tokens',0)<1:return None
        row={'request_id':rid,'service':'newsapi_ai','kind':kind,'parameters':params,'status':'reserved'};self.log['requests'].append(row);self.checkpoint();t=time.perf_counter()
        try:
            url='https://eventregistry.org/api/v1/'+('usage' if kind=='usage' else 'article/getArticle')
            response=requests.post(url,json=params|{'apiKey':self.keys['NEWSAPI_AI_KEY']},timeout=(8,50),allow_redirects=False)
            row.update(http_status=response.status_code,seconds=round(time.perf_counter()-t,3));data=response.json()
            if response.status_code!=200 or data.get('error'):
                row.update(status='failed',error_type='HTTP_or_API_error');self.log['newsapi_stopped']=True;self.log['errors'].append(dict(row));return None
            row.update(status='completed',response_keys=list(data))
            if kind=='usage':
                row['usage']={k:data[k] for k in ['availableTokens','usedTokens'] if k in data};self.log['remaining_tokens']=max(0,data.get('availableTokens',0)-data.get('usedTokens',0))
            else:self.log['remaining_tokens']-=1
            return data
        except Exception as ex:
            row.update(status='failed',error_type=type(ex).__name__,seconds=round(time.perf_counter()-t,3));self.log['newsapi_stopped']=True;self.log['errors'].append(dict(row));return None
        finally:self.checkpoint()
    def load(self):
        return {'metadata_articles':len(self.metadata),'prior_event_datasets':sorted({x['dataset'] for x in self.events}),'newsapi_key_present':bool(self.keys.get('NEWSAPI_AI_KEY')),'local_model_present':(self.root/'.venv/models/all-MiniLM-L6-v2').is_dir(),'local_generative_model':'none found in project model directory; no model downloaded','cache_replay':self.replay}
    def select(self):
        if self.replay:return pd.DataFrame(self.targets)[['event_id','representative_title','article_count','country_count']]
        by_id={x['article_id']:x for x in self.metadata if x['provider']=='newsapi_ai' and x.get('provider_article_id')}
        candidates=[e for e in self.events if e['dataset']=='newsapi_ai' and e['country_count']>=2 and len(set(e['article_ids'])&set(by_id))>=2]
        candidates.sort(key=lambda e:(e['country_count'],e['article_count']),reverse=True)
        # One well-supported candidate is enough; don't force three topics.
        self.targets=candidates[:1]
        for event in self.targets:
            self.selected.extend(dict(by_id[i],selected_event_id=event['event_id']) for i in event['article_ids'] if i in by_id)
        for m in self.selected:
            policy=dict(m['permissions']);policy['private_evaluation_conditions_satisfied']=policy.get('temporary_processing_permission') in ['allowed','conditional'] and 'private' in policy.get('condition_satisfied_for_this_run','').lower()
            policy['permission_review_status']='prior_terms_reused_for_private_local_pipeline_evaluation; no_vendor_contact_no_general_research_expansion';m['phase07_permissions']=policy
        self.save(self.out/'selected_events.json',self.targets);self.save(self.out/'article_metadata.json',self.selected)
        return pd.DataFrame([{'event_id':e['event_id'],'representative_title':e['representative_title'],'article_count':e['article_count'],'country_count':e['country_count']} for e in self.targets])
    def acquire(self):
        if self.replay:return {'status':'derived_cache_reused_no_reacquisition','prior_retrieved':self.log.get('retrieved_articles',0),'new_requests':0}
        if not self.selected:return {'status':'no_selected_event','retrieved':0}
        usage=self.call('usage',{},'phase07_usage_before')
        if usage is None:return {'status':'usage_authentication_or_quota_unavailable','retrieved':0}
        selected=[m for m in self.selected if permission_satisfied(m['phase07_permissions'],'temporary_processing_permission')]
        params={'articleUri':[m['provider_article_id'] for m in selected],'resultType':'info','infoArticleBodyLen':-1,'includeArticleAuthors':True,'includeSourceLocation':True,'includeArticleOriginalArticle':True}
        data=self.call('details',params,'phase07_batch_article_details')
        if data is None:return {'status':'batch_failed_or_quota_blocked','retrieved':0}
        results={}
        for key,obj in data.items():
            if isinstance(obj,dict):
                article=obj.get('info') or obj
                if isinstance(article,dict) and ('body' in article or 'title' in article):results[str(article.get('uri') or key)]=article
        retrieved_at=datetime.now(timezone.utc).isoformat()
        for meta in selected:
            a=results.get(str(meta['provider_article_id']))
            if not a:continue
            text=a.get('body') or ''
            self.contents.append({'meta':meta,'article':{k:a.get(k) for k in ['uri','title','url','dateTimePub','dateTime','dateTimeMod','isDuplicate','originalArticle','source']},'text':text,'authors':author_names(a.get('authors')),'retrieved_at':retrieved_at})
        self.log['retrieved_articles']=len(self.contents);self.log['article_details_response_shape']='URI -> info';self.log['requested_article_uris']=params['articleUri'];self.checkpoint()
        return {'requested_articles':len(selected),'retrieved_articles':len(self.contents),'body_received':sum(bool(x['text']) for x in self.contents),'raw_or_quote_saved':False}
    def validate(self):
        if self.replay:return pd.DataFrame(self.validation)
        target_map={e['event_id']:e for e in self.targets};received={x['meta']['article_id']:x for x in self.contents};self.validation=[]
        for meta in self.selected:
            item=received.get(meta['article_id']);policy=meta['phase07_permissions']
            row={'article_id':meta['article_id'],'source':meta['media_name'],'country':meta['source_country'],'event_id':meta['selected_event_id'],'local_permission':policy['temporary_processing_permission'],'external_permission':policy['external_api_permission'],'raw_storage_permission':policy['raw_storage_permission'],'raw_text_stored':False,'quotes_stored':False}
            if not item:row.update(quality_passed=False,engine='C_restricted',reason='content_not_retrieved_or_RAM_lost_no_automatic_retry');self.validation.append(row);continue
            a=item['article'];text=item['text'];q=assess(meta['title'],text)
            url_ok=canonical_url(a.get('url',''))==meta['canonical_url'];words_old=set(re.findall(r'\w+',meta['title'].lower()));words_new=set(re.findall(r'\w+',(a.get('title') or '').lower()));title_match=len(words_old&words_new)/max(1,len(words_old|words_new))
            expected=expanded_elements(target_map[meta['selected_event_id']]['representative_title']);actual=expanded_elements(text)
            names=expected['actors']-{'israel','iran','saudi','un','lebanon'};related=bool(len(names&actual['actors'])>=min(2,len(names)) and bool(expected['actions']&actual['actions']))
            pub=a.get('dateTimePub') or a.get('dateTime');date_ok=bool(pub and meta['published_at'] and str(pub)[:10]==meta['published_at'][:10])
            spans=sentences(text);completeness=sum(bool(re.search(r'[.!?][”\"\')\]]?$',s)) for _,_,s in spans)/max(1,len(spans))
            passed=bool(q['content_quality_passed'] and url_ok and title_match>=.5 and related and date_ok)
            row.update(quality_passed=passed,word_count=q['word_count'],character_count=q['character_count'],sentence_count=len(spans),sentence_terminal_punctuation_fraction=completeness,truncation_marker=q['truncation_marker'],ad_menu_signals=q['advert_menu_signals'],duplicate_sentence_count=q['duplicate_sentence_count'],title_overlap=round(title_match,4),body_title_lexical_screen_passed=bool(q['title_body_term_overlap']),title_body_semantic_support='unverified',article_url_identity_match=url_ok,event_relevance_rule_passed=related,provider_publication_date_match=date_ok,published_at=pub,publication_independently_verified=False,full_article_verified=False,evidence_scope='available_body_extent_unverified',engine=route_engine(policy,passed),reason='local_rules_available_scope_only' if passed else 'quality_identity_event_or_date_gate_failed',subtitle_available=False,description_available=False)
            item['quality_passed']=passed;item['engine']=row['engine'];item['quality']=q
            self.validation.append(row)
        self.csv(self.out/'content_validation.csv',self.validation);return pd.DataFrame(self.validation)
    def origins(self):
        if self.replay:return pd.DataFrame(self.independence)
        os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
        from sentence_transformers import SentenceTransformer
        self.model=SentenceTransformer(str(self.root/'.venv/models/all-MiniLM-L6-v2'),device='cpu',local_files_only=True,trust_remote_code=False)
        usable=[x for x in self.contents if x.get('quality_passed')]
        self.independence,self.pairs,self.tfidf,self.semantic=analyze_independence(usable,self.model);self.usable_ids=[x['meta']['article_id'] for x in usable]
        self.csv(self.out/'source_independence.csv',self.independence);self.csv(self.eval/'article_similarity_pairs.csv',self.pairs)
        np.save(self.eval/'tfidf_similarity.npy',self.tfidf);np.save(self.eval/'minilm_similarity.npy',self.semantic)
        return pd.DataFrame(self.independence)
    def reserve_openai(self):
        if sum(x['service']=='openai' for x in self.log['requests'])>=10:raise ValueError('OpenAI request limit exhausted')
        self.log['requests'].append({'request_id':'openai_'+str(sum(x['service']=='openai' for x in self.log['requests'])),'service':'openai','status':'reserved','model':'gpt-5.4-mini'});self.checkpoint()
    def framing(self):
        if self.replay:return self.framing_table()
        by_id={x['meta']['article_id']:x for x in self.contents};event_map={e['event_id']:e for e in self.targets};self.analyses=[]
        for meta in self.selected:
            item=by_id.get(meta['article_id']);event=event_map[meta['selected_event_id']];engine=item.get('engine','C_restricted') if item else 'C_restricted'
            if engine=='B_local_rules':analysis=analyze_local(meta,item['text'],event,meta['phase07_permissions'],item['retrieved_at'])
            elif engine=='A_openai_structured':
                from openai import OpenAI
                try:
                    analysis,usage=analyze_openai(meta,item['text'],event,meta['phase07_permissions'],OpenAI(api_key=self.keys.get('OPENAI_API_KEY'),max_retries=0),self.reserve_openai)
                    self.log['requests'][-1].update(status='completed',usage=usage)
                except Exception as ex:analysis=analyze_restricted(meta,event,'permitted_external_engine_failed_no_retry');self.log['errors'].append({'service':'openai','error_type':type(ex).__name__})
            else:analysis=analyze_restricted(meta,event,'Unavailable, failed quality gate or scoped local processing unauthorized')
            self.analyses.append(analysis)
        self.save(self.out/'article_framing_analyses.json',[a.model_dump() for a in self.analyses]);self.checkpoint();return self.framing_table()
    def framing_table(self):
        return pd.DataFrame([{'article_id':a.article_id,'source':a.source_name,'country':a.source_country,'engine':a.analysis_engine,'status':a.analysis_status,'framing_types':'; '.join(a.framing_types),'main_actors':'; '.join(a.main_actors[:8]),'action_state':a.action_state,'statements':len(a.statements)} for a in self.analyses])
    def extract(self):
        records=[s.model_dump() for a in self.analyses for s in a.statements]
        for typ,name in [('fact_candidate','fact_candidates'),('claim','attributed_claims'),('interpretation','interpretations')]:self.save(self.out/(name+'.json'),[s for s in records if s['statement_type']==typ])
        return pd.DataFrame([{'type':t,'count':sum(s['statement_type']==t for s in records)} for t in ['fact_candidate','claim','interpretation']])
    def compare(self):
        if not self.replay:self.comparisons=[compare_event(e,self.analyses,self.independence) for e in self.targets]
        self.save(self.out/'event_framing_comparisons.json',self.comparisons)
        return self.framing_table()
    def common(self):
        return pd.DataFrame([{'event_id':e['event_id'],'shared_rule_patterns':len(e['common_information_candidates']),'media_specific_rule_patterns':len(e['media_specific_information']),'conflicting_claim_candidates':len(e['conflicting_claim_candidates']),'verified_common_facts':0,'semantic_support_verified':False} for e in self.comparisons])
    def readiness(self):
        result=[]
        for e in self.comparisons:
            synd=sum(x['independence_status']=='syndicated_reporting' for x in self.independence)
            result.append({'event_id':e['event_id'],'analysed_articles':e['article_count'],'country_count':e['country_count'],'local_rule_framing_comparison_completed':e['article_count']>=2,'evidence_locator_count':sum(len(a.evidence) for a in self.analyses),'independent_source_count':None,'syndicated_reporting_articles':synd,'fact_candidates_extracted':sum(s.statement_type=='fact_candidate' for a in self.analyses for s in a.statements),'cross_verification_queue_schema_ready':True,'external_LLM_ready':False,'cross_verification_ready':False,'neutral_summary_ready':False,'phase08_can_develop':True,'phase08_actual_verification_ready':False,'limitations':'FCI are coarse rule candidates; proposition support, independent origins, source snapshots/reacquisition and scoped rights must be checked in next phase.'})
        self.csv(self.out/'event_analysis_readiness.csv',result);return pd.DataFrame(result)
    def plot(self):
        os.environ['MPLCONFIGDIR']=str(self.root/'.venv/matplotlib');import matplotlib;matplotlib.use('Agg');import matplotlib.pyplot as plt
        paths=[];usable=[a for a in self.analyses if a.analysis_engine!='C_restricted']
        def save(name):
            path=self.eval/(name+'.png');plt.tight_layout();plt.savefig(path,dpi=140);plt.close();paths.append(str(path.relative_to(self.root)))
        if not usable:return paths
        valid=pd.DataFrame(self.validation).set_index('article_id');names=[a.source_name for a in usable]
        plt.figure(figsize=(10,6));plt.barh(names,[valid.loc[a.article_id,'word_count'] for a in usable]);plt.xlabel('Words in retrieved API content');plt.title('Available content length; full completeness unverified');save('media_content_length')
        matrix=np.load(self.eval/'tfidf_similarity.npy')
        if matrix.size:
            fig,ax=plt.subplots(figsize=(10,8));im=ax.imshow(matrix,vmin=0,vmax=1,cmap='viridis');ax.set_xticks(range(len(names)),names,rotation=70,ha='right');ax.set_yticks(range(len(names)),names);ax.set_title('TF-IDF body similarity (not independent corroboration)');fig.colorbar(im,ax=ax);save('article_similarity_heatmap')
        statuses=Counter(x['independence_status'] for x in self.independence);plt.figure(figsize=(9,5));plt.bar(statuses.keys(),statuses.values());plt.ylabel('Articles');plt.xticks(rotation=15);plt.title('Origin assessment; no independently verified original reporting');save('source_independence_distribution')
        frame_types=sorted({f for a in usable for f in a.framing_types});frame=np.array([[a.frame_signal_counts.get(f,0) for f in frame_types] for a in usable]);fig,ax=plt.subplots(figsize=(12,7));im=ax.imshow(frame,aspect='auto',cmap='Blues');ax.set_xticks(range(len(frame_types)),frame_types,rotation=35,ha='right');ax.set_yticks(range(len(names)),names);ax.set_title('Sentence-level lexical frame signals (not bias scores)');fig.colorbar(im,ax=ax);save('media_framing_types')
        actors=sorted({x for a in usable for x in a.main_actors});fig,ax=plt.subplots(figsize=(11,7));ax.imshow([[int(x in a.main_actors) for x in actors] for a in usable],aspect='auto',cmap='Blues');ax.set_xticks(range(len(actors)),actors,rotation=40,ha='right');ax.set_yticks(range(len(names)),names);ax.set_title('Observed actor presence in available text');save('media_actor_presence')
        labels=['fact_candidate','claim','interpretation'];plt.figure(figsize=(8,5));plt.bar(labels,[sum(s.statement_type==t for a in usable for s in a.statements) for t in labels]);plt.ylabel('Rule-classified candidates');plt.title('FCI candidates; no independent truth verification');save('fact_claim_interpretation_distribution')
        plt.figure(figsize=(9,5));plt.bar(['Shared rule patterns','Conflicting claim candidates'],[sum(len(e['common_information_candidates']) for e in self.comparisons),sum(len(e['conflicting_claim_candidates']) for e in self.comparisons)]);plt.title('Coarse shared patterns; contradiction detection requires semantic review');save('event_common_and_conflict_candidates')
        return paths
    def finish(self):
        if not self.replay:self.call('usage',{},'phase07_usage_after')
        self.framing_table().to_csv(self.eval/'media_framing_comparison.csv',index=False,encoding='utf-8-sig');self.csv(self.eval/'content_quality_comparison.csv',self.validation)
        counts=Counter(x['independence_status'] for x in self.independence);self.csv(self.eval/'source_independence_summary.csv',[{'status':k,'count':v,'independence_verified':False} for k,v in counts.items()]);engine_counts=Counter(a.analysis_engine for a in self.analyses);self.csv(self.eval/'analysis_engine_summary.csv',[{'engine':k,'count':v} for k,v in engine_counts.items()])
        self.extract();self.compare();ready=self.readiness();plots=self.plot()
        pointers=[p for a in self.analyses for p in a.evidence];statements=[s for a in self.analyses for s in a.statements]
        self.log.update(completed=True,selected_events=len(self.targets),selected_articles=len(self.selected),analysed_articles=sum(a.analysis_engine!='C_restricted' for a in self.analyses),engine_counts=dict(engine_counts),statement_counts=dict(Counter(s.statement_type for s in statements)),quote_location_checks=sum(p.span_located for p in pointers),evidence_pointers=len(pointers),semantic_support_verified=False,confirmed_independent_sources=None,cross_verification_ready=False,external_article_transmissions=sum(x['service']=='openai' for x in self.log['requests']),source_independence_counts=dict(counts),plots=plots,processing_seconds=self.log.get('processing_seconds',round(time.perf_counter()-self.started,3)) if self.replay else round(time.perf_counter()-self.started,3),cache_replay=self.replay,last_execution_used_source_text=not self.replay,actual_api_http_seconds=round(sum(x.get('seconds',0) for x in self.log['requests']),3),raw_text_persisted=False,source_quotes_persisted=False)
        self.checkpoint();self.contents.clear();return {'events':self.log['selected_events'],'analysed_articles':self.log['analysed_articles'],'engine_counts':self.log['engine_counts'],'statement_counts':self.log['statement_counts'],'api_calls':dict(Counter(x['service'] for x in self.log['requests'])),'plots':plots,'raw_text_in_memory_cleared':not self.contents,'phase08_actual_verification_ready':False}
