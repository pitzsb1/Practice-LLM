"""Bounded private API-feasibility experiment, independent permissions, no body archive."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import hashlib,json,time,re,os
import numpy as np
import pandas as pd
from dotenv import dotenv_values
from tools.newsapi_ai_client import NewsApiAiClient
from tools.gnews_client import GNewsClient
from tools.news_content_quality import assess
from tools.news_search import canonical_url
from schemas.news_article import NewsArticle
from agents.event_clustering import normalize_title,cluster_labels,make_events
from agents.event_expansion import identity_check,event_query,prioritize_events


class LiveExperiment:
    def __init__(self,root,preflight=None):
        self.root=Path(root);self.started=time.perf_counter();self.now=datetime.now(timezone.utc)
        self.day=self.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        self.raw=self.root/'data/raw/news_api_experiment'/self.day;self.out=self.root/'data/processed/news_api_experiment'/self.day
        self.eval=self.root/'outputs/evaluation/news_api_experiment'/self.day
        for p in (self.raw,self.out,self.eval):p.mkdir(parents=True,exist_ok=True)
        self.logpath=self.root/'outputs/logs'/f'news_api_live_experiment_{self.day}.json'
        self.log=json.loads(self.logpath.read_text()) if self.logpath.exists() else {'run_date':self.day,'as_of':self.now.isoformat(),'requests':[],'errors':[],'openai_calls':0,'tavily_calls':0,'automatic_retries':False}
        self.now=datetime.fromisoformat(self.log['as_of']);self.start=self.now-timedelta(days=7)
        self.keys=dotenv_values(self.root/'.env');self.clients={'newsapi_ai':NewsApiAiClient(self.keys.get('NEWSAPI_AI_KEY')),'gnews':GNewsClient(self.keys.get('GNEWS_API_KEY'))}
        self.rows=[];self.accounts=self.log.get('accounts',{});
        for account in self.accounts.values():
            usage=account.get('usage',{})
            if isinstance(usage.get('availableTokens'),(int,float)) and isinstance(usage.get('usedTokens'),(int,float)):
                account['remaining_tokens']=usage['availableTokens']-usage['usedTokens']
        self.native_events=[];self.cluster_comparison=[];self.event_sets={};self.expansions=[]
        for provider in self.clients:
            p=self.raw/(provider+'_metadata.json')
            if p.exists():self.rows.extend(json.loads(p.read_text()))
        self.old=[NewsArticle.model_validate(x) for x in json.loads((self.root/'data/processed/latest_news/2026-11-30/v2/articles_cleaned.json').read_text())]
        self.settings=json.loads((self.root/'configs/event_discovery.json').read_text())
        if preflight and not self.log['requests']:self.import_preflight(preflight)

    def scrub(self,value):
        if isinstance(value,dict):return {k:self.scrub(v) for k,v in value.items() if k.lower() not in ('apikey','api_key','authorization','x-api-key','content','body','description','raw_response')}
        if isinstance(value,list):return [self.scrub(v) for v in value]
        if isinstance(value,str):
            for k in ('NEWSAPI_AI_KEY','GNEWS_API_KEY'):
                if self.keys.get(k):value=value.replace(self.keys[k],'[REDACTED]')
        return value
    def save(self,path,data):
        Path(path).write_text(json.dumps(self.scrub(data),ensure_ascii=False,indent=2,default=str)+'\n')
    def csv(self,path,rows,columns=None):
        pd.DataFrame(rows,columns=columns).to_csv(path,index=False,encoding='utf-8-sig')
    def persist(self):
        self.log['accounts']=self.accounts
        self.save(self.logpath,self.log)
        for p in self.clients:self.save(self.raw/(p+'_metadata.json'),[x for x in self.rows if x['provider']==p])
        self.save(self.raw/'collection_errors.json',self.log['errors'])
    def count(self,p):return sum(x['provider']==p for x in self.log['requests'])

    def import_preflight(self,path):
        data=json.loads(Path(path).read_text())
        for p,v in data.items():
            entry={'provider':p,'kind':'usage' if p=='newsapi_ai' else 'articles','request_id':'preflight_'+p,'status':'completed','http_status':v.get('http_status'),'elapsed_seconds':v.get('elapsed_seconds'),'parameters':v.get('parameters',{}),'headers':v.get('headers',{}),'response_keys':v.get('response_keys',[]),'article_count':len(v.get('articles',[]))}
            if p=='newsapi_ai':entry['usage']=v.get('usage',{})
            self.log['requests'].append(entry)
            self.accounts[p]={'authentication_success':v.get('http_status')==200,'plan':'unknown','education_approved':'unknown','remaining_requests':'unknown','quota_verified':False,'plan_not_inferred_from_key':True}
            if p=='newsapi_ai':
                u=v.get('usage',{});self.accounts[p].update(usage=u,remaining_tokens=u.get('availableTokens'),quota_verified=isinstance(u.get('availableTokens'),(int,float)),free_evaluation_inference='2000 available,0used consistent with free grant; exact plan not returned')
            else:
                self.accounts[p].update(article_return_limit_observed=10,content_access='short_text_observed; no education/full-body entitlement verified',freshness='requested through now minus12h for unknown plan',preflight_information_field='not retained; do not infer account plan')
                for a in v.get('articles',[]):
                    q=a['content_metrics'];over=set(q['title_term_overlap'])
                    actor=bool(over&{'iran','israel','israeli','palestinians','palestinian','saudi','houthis','hamas','military','government'})
                    action=bool(over&{'attacks','attack','killed','military','troops','warns','threaten','ceasefire','peace'})
                    passed=actor and action and q['word_count']>=25 and not q['ad_menu_signals']
                    q.update(content_received=q['characters']>0,content_quality_passed=passed,character_count=q.pop('characters'),content_level=2 if passed else 1,
                        description_present=a.get('description_present',False),description_word_count=a.get('description_words',0),specific_actor_signal=actor,action_signal=action,
                        quality_validation_scope='preflight_saved_token_overlap_rule_only; raw discarded',full_article_verified=False,completeness_status='free_cap_suspected_not_verified',raw_text_persisted=False)
                    self.add(a,p,q,'initial',request_id=entry['request_id'])
        self.persist()

    def request(self,p,kind,params,rid,phase='initial'):
        previous=next((x for x in self.log['requests'] if x['request_id']==rid),None)
        if previous:
            if kind=='events':self.native_events=previous.get('event_metadata',[])
            return previous
        if self.count(p)>=10: return {'status':'skipped_budget','provider':p}
        account=self.accounts.get(p,{})
        if not self.keys.get('NEWSAPI_AI_KEY' if p=='newsapi_ai' else 'GNEWS_API_KEY') or account.get('authentication_success') is False:
            return {'status':'skipped_missing_key_or_auth','provider':p}
        if p=='newsapi_ai' and kind!='usage':
            cost=5 if kind=='events' else 1
            if account.get('remaining_tokens',0)<cost:
                return {'status':'skipped_unconfirmed_or_insufficient_quota','provider':p}
        if account.get('stopped'):return {'status':'skipped_service_stopped','provider':p}
        row={'request_id':rid,'provider':p,'kind':kind,'parameters':params,'phase':phase,'status':'reserved','requested_at':datetime.now(timezone.utc).isoformat()}
        self.log['requests'].append(row);self.persist();t=time.perf_counter()
        try:
            response=self.clients[p].request(kind,params)
            row.update(http_status=response.status_code,elapsed_seconds=round(time.perf_counter()-t,3),headers={k:v for k,v in response.headers.items() if k.lower() in ['x-token-cost','x-tokens-used','x-remaining-tokens','x-ratelimit-limit','x-ratelimit-remaining','x-ratelimit-reset','x-request-cost']})
            data=response.json();row['response_keys']=list(data) if isinstance(data,dict) else [];row['status']='completed' if response.status_code==200 and not data.get('error') else 'failed'
            if row['status']!='completed':
                row['error']=self.scrub(data.get('errors') or data.get('error') or 'unexpected_response');account['stopped']=True
                self.log['errors'].append({k:v for k,v in row.items() if k!='parameters'});return row
            account['authentication_success']=True
            if kind=='usage':
                row['usage']={k:data[k] for k in ('availableTokens','usedTokens') if k in data};account['usage']=row['usage'];account['remaining_tokens']=data.get('availableTokens',0)-data.get('usedTokens',0)
            elif kind=='events':
                obj=data.get('events',{});events=obj.get('results',[]) if isinstance(obj,dict) else []
                self.native_events=[{'uri':e.get('uri'),'eventDate':e.get('eventDate'),'title':e.get('title'),'totalArticleCount':e.get('totalArticleCount')} for e in events];row['event_count']=len(events);row['event_metadata']=self.native_events
                account['remaining_tokens']-=5
            else:
                obj=data.get('articles',{});articles=obj.get('results',[]) if p=='newsapi_ai' and isinstance(obj,dict) else obj if isinstance(obj,list) else []
                row.update(article_count=len(articles),total_results=obj.get('totalResults') if isinstance(obj,dict) else data.get('totalArticles'),article_fields=sorted({k for a in articles for k in a}))
                if p=='gnews':
                    # Account annotations may reveal actual free/paid restrictions. No exact plan is guessed.
                    row['information']=self.scrub(data.get('information'));account['response_information']=row['information']
                    account['article_return_limit_observed']=max(account.get('article_return_limit_observed',0),len(articles))
                else:account['remaining_tokens']-=1
                for a in articles:
                    quality=assess(a.get('title',''),a.get('body') if p=='newsapi_ai' else a.get('content'),a.get('description'),p)
                    self.add(a,p,quality,phase,rid)
                # source text survives only in this request's memory, never a checkpoint.
                del articles
        except Exception as exc:
            row.update(status='failed',error_type=type(exc).__name__,elapsed_seconds=round(time.perf_counter()-t,3));account['stopped']=True
            self.log['errors'].append({k:v for k,v in row.items() if k!='parameters'})
        finally:self.accounts[p]=account;self.persist()
        return row

    def add(self,a,p,quality,phase,request_id):
        url=canonical_url(a.get('url',''));title=a.get('title')
        if not url or not title:return
        existing=next((x for x in self.rows if x['canonical_url']==url and x['provider']==p),None)
        if existing:
            existing['seen_in_requests']=list(dict.fromkeys(existing.get('seen_in_requests',[])+[request_id]));return
        source=a.get('source') or {};country=None;basis='unknown'
        if p=='gnews':country=source.get('country');basis='API source.country publisher country' if country else 'unknown'
        else:
            loc=source.get('location') or {};c=loc.get('country') or (loc if loc.get('type')=='country' else {})
            if isinstance(c,dict):country=(c.get('label') or {}).get('eng') if isinstance(c.get('label'),dict) else c.get('label');country=country or c.get('name') or c.get('uri','').rsplit('/',1)[-1] or None
            basis='API source.location country' if country else 'unknown'
        if country:
            country={'us':'United States','gb':'United Kingdom','in':'India','sg':'Singapore','il':'Israel','tr':'Turkey','qa':'Qatar','sa':'Saudi Arabia','fr':'France','au':'Australia','ca':'Canada','pk':'Pakistan','cn':'China','ae':'United Arab Emirates'}.get(country,country.replace('_',' '))
        stamp=a.get('dateTimePub') or a.get('publishedAt') or a.get('dateTime');date_basis='provider_publish_timestamp' if a.get('dateTimePub') or a.get('publishedAt') else 'provider_datetime_not_independently_publish_verified'
        try:dt=datetime.fromisoformat(stamp.replace('Z','+00:00'));dt=dt if dt.tzinfo else None
        except (ValueError,AttributeError):dt=None
        combined=title.lower();geography=bool(re.search(r'\b(gaza|israel|israeli|iran|iranian|lebanon|lebanese|yemen|houthi|houthis|syria|syrian|palestinian|palestine|hamas|hezbollah|red sea|saudi)\b',combined));conflict=bool(re.search(r'\b(war|conflict|attack\w*|strik\w*|struck|kill\w*|military|missile\w*|ceasefire|truce|troops|hostage\w*|unity|netanyahu|border|humanitarian|aid|sanction\w*|nuclear|peace|defen\w*)\b',combined))
        policy=self.permission(p)
        row={'article_id':'api_'+hashlib.sha256(url.encode()).hexdigest()[:24],'provider':p,'phase':phase,'seen_in_requests':[request_id],
            'title':title,'url':a.get('url'),'canonical_url':url,'published_at':dt.isoformat() if dt else None,'date_basis':date_basis,'published_date_independently_verified':False,
            'in_rolling_7day_window':bool(dt and self.start<=dt<=self.now),'media_name':source.get('title') or source.get('name') or urlsplit(url).hostname,
            'media_domain':urlsplit(source.get('url') or url).hostname or source.get('uri'),'source_country':country,'country_basis':basis,
            'language':a.get('lang') or 'unknown','provider_article_id':a.get('uri') or a.get('id'),'provider_event_uri':a.get('eventUri'),
            'provider_is_duplicate':a.get('isDuplicate'),'wire_service':None,'independence_status':'unknown','article_exists_status':'API_returned_original_URL_not_publisher_content_verified',
            'subtitle_present':bool(a.get('subtitle') or a.get('subTitle')),'authors_metadata_present':bool(a.get('authors')),
            'event_relevance_status':'topic_match_needs_same_event_review' if geography and conflict else 'indirect_or_unverified','content_quality':quality,'permissions':policy}
        row.update(content_received=quality['content_received'],content_quality_passed=quality['content_quality_passed'],local_analysis_ready=bool(quality['content_quality_passed'] and geography and conflict),
            local_analysis_scope='private_API_feasibility_only_not_general_research_authorization',external_llm_analysis_ready=False,raw_storage_ready=False)
        self.rows.append(row)

    def permission(self,p):
        return {'access_status':'allowed','local_processing_permission':'conditional','temporary_processing_permission':'conditional','raw_storage_permission':'unknown',
            'external_api_permission':'unknown','derived_output_storage_permission':'conditional','display_permission':'unknown',
            'permission_evidence_url':self.clients[p].terms_url,'permission_review_status':'private_provider_evaluation_scope_reviewed_publisher_rights_not_blanket_granted',
            'condition_satisfied_for_this_run':'private content/coverage API evaluation only; no publication, body archive, external LLM, production or actual research',
            'api_vendor_permission':'free evaluation expressly allowed' if p=='newsapi_ai' else 'personal academic evaluation noncommercial API license; reasonable caching permitted',
            'publisher_rights_status':'separate_review_required','raw_body_policy':'RAM_only_discard_after_metrics','checked_at':self.day}

    def environment(self):
        import platform
        return {'python':platform.python_version(),'project':str(self.root),'key_presence':{k:bool(self.keys.get(k)) for k in ['NEWSAPI_AI_KEY','GNEWS_API_KEY']},'existing_RSS_valid_date_articles':len(self.old),'existing_RSS_collection_metadata_articles':97,'threshold':self.settings['selected_threshold'],'hours':self.settings['maximum_publication_gap_hours'],'no_external_embedding_calls':True}
    def auth(self):
        # Fresh runs authenticate normally; existing runs reuse the journal, without depending on a temp file.
        if not any(x['request_id']=='preflight_newsapi_ai' for x in self.log['requests']):
            self.request('newsapi_ai','usage',{},'preflight_newsapi_ai')
        if not any(x['request_id']=='preflight_gnews' for x in self.log['requests']):
            self.request('gnews','articles',{'q':'(Gaza OR Israel OR Iran OR Lebanon OR Yemen) AND (war OR conflict OR ceasefire OR attack)','lang':'en','from':self.start.strftime('%Y-%m-%dT%H:%M:%SZ'),'to':(self.now-timedelta(hours=12)).strftime('%Y-%m-%dT%H:%M:%SZ'),'max':10,'page':1,'sortby':'publishedAt'},'preflight_gnews')
        return self.accounts
    def newsapi_first(self):
        params=NewsApiAiClient.articles_params(self.start.date().isoformat(),self.now.date().isoformat())
        return self.request('newsapi_ai','articles',params,'newsapi_initial100')
    def gnews_first(self):return next(x for x in self.log['requests'] if x['request_id']=='preflight_gnews')
    def collect(self):
        initial=[x for x in self.rows if x['provider']=='gnews'];has_signal=any(x['event_relevance_status'].startswith('topic_match') for x in initial)
        if has_signal:
            base=next(x['parameters'] for x in self.log['requests'] if x['request_id']=='preflight_gnews')
            for page in range(2,8):
                result=self.request('gnews','articles',base|{'page':page},f'gnews_page_{page}')
                if result.get('status')!='completed' or result.get('article_count',0)<10:break
        self.log['collection_decision']='Reuse first responses; NewsAPI maximum100 initial; GNews pages2-7 at observed10/page; reserve up to3 event searches; relevance and quality are separate.'
        self.persist();return self.summary()
    def normalize(self):
        # Keep per-provider provenance, merge identical canonical URL across providers.
        self.log['unique_provider_candidates_before_cap']={p:max(self.log.get('unique_provider_candidates_before_cap',{}).get(p,0),len([x for x in self.rows if x['provider']==p])) for p in self.clients}
        selected=[]
        for provider in self.clients:
            candidates=[x for x in self.rows if x['provider']==provider]
            candidates.sort(key=lambda x:(x['event_relevance_status'].startswith('topic_match'),x['phase']=='expansion',x['content_quality_passed']),reverse=True)
            selected.extend(candidates[:100])
        self.rows=selected
        for x in self.rows:
            q=x['content_quality']
            if q['content_level']==3 and not q.get('truncation_marker'):
                q['content_level']=2;q['completeness_status']='body_present_extent_unverified'
        url_file=self.out/'url_verification.json'
        url_checks={x['article_id']:x for x in json.loads(url_file.read_text())} if url_file.exists() else {}
        for x in self.rows:
            x['article_type']='opinion_analysis' if re.search(r'/opinion|/analysis| - analysis$| - opinion$',x['url']+' '+x['title'],re.I) else 'news_report_candidate'
            x['article_type_basis']='URL/title indicator only; not full genre verification'
            x['local_analysis_ready']=bool(x['content_quality_passed'] and x['event_relevance_status'].startswith('topic_match') and x['article_type']=='news_report_candidate')
            if x['source_country']=='my':x['source_country']='Malaysia'
            x['publisher_url_head_status']=url_checks.get(x['article_id'],{}).get('verification_status','not_checked')
            x['publisher_url_head_http_status']=url_checks.get(x['article_id'],{}).get('http_status')
        merged={}
        for x in self.rows:
            key=x['canonical_url']
            if key not in merged:merged[key]=dict(x,providers=[x['provider']])
            else:
                old=merged[key];old['providers']=list(dict.fromkeys(old['providers']+[x['provider']]))
                if x['content_quality']['content_level']>old['content_quality']['content_level']:
                    providers=old['providers'];merged[key]=dict(x,providers=providers)
        self.normalized=list(merged.values());self.save(self.out/'normalized_articles.json',self.normalized)
        return {'provider_rows':len(self.rows),'unique_urls':len(self.normalized),'cross_provider_url_duplicates':len(self.rows)-len(self.normalized)}
    def quality(self):
        records=[]
        for p in self.clients:
            selected=sorted([x for x in self.rows if x['provider']==p],key=lambda x:x['content_quality'].get('quality_validation_scope','').startswith('preflight'))
            records.extend({'article_id':x['article_id'],'provider':p,'title':x['title'],'url':x['url'],'sample_rule_reviewed':i<5,'sample_review_type':'local_rule_outputs_and_metadata_review_no_semantic_gold',**x['content_quality']} for i,x in enumerate(selected))
        self.csv(self.out/'content_quality_summary.csv',records)
        return pd.DataFrame(records).drop(columns=['title_body_term_overlap','sample_review'],errors='ignore')
    def permissions(self):
        self.csv(self.out/'article_permission_status.csv',[{'article_id':x['article_id'],'provider':x['provider'],**x['permissions'],**{k:x[k] for k in ('content_received','content_quality_passed','local_analysis_ready','external_llm_analysis_ready','raw_storage_ready','local_analysis_scope')}} for x in self.rows])
        return pd.DataFrame([{'provider':p,'raw_body_saved':False,'external_LLM_transmitted':False,'scope':'private feasibility evaluation only; actual research clearance unresolved'} for p in self.clients])
    def article_models(self,providers=None,include_old=False):
        rows=[x for x in self.normalized if (providers is None or set(providers)&set(x['providers'])) and x['in_rolling_7day_window'] and x['event_relevance_status'].startswith('topic_match') and x['language'] in ('en','eng') and x.get('article_type')!='opinion_analysis']
        converted=[]
        for x in rows:
            if not x['published_at']:continue
            converted.append(NewsArticle(article_id=x['article_id'],source_id=x['media_domain'] or x['media_name'],source_name=x['media_name'],source_country=x['source_country'] or 'Unknown',source_type='news_api_publisher',title=x['title'],url=x['url'],canonical_url=x['canonical_url'],published_at=x['published_at'],collected_at=self.now,language='en',date_verified=True,relevance_status='matched_local_topic_rule',collection_method='news_api_live',date_basis=x['date_basis'],processing_permission='allowed',storage_permission='allowed',metadata_scope='private_API_evaluation_minimal_metadata_only; timestamp valid but publisher date not independently confirmed'))
        if include_old:
            existing={x.canonical_url for x in converted};converted.extend(a for a in self.old if a.canonical_url not in existing and a.published_at and a.date_verified and a.published_at<=self.now)
        return converted
    def cluster_group(self,articles,label):
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        if not articles:return [],np.zeros((0,0))
        texts=[normalize_title(a.title) for a in articles];v=self.model.encode(texts,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)
        semantic=np.clip(v@v.T,0,1);lexical=cosine_similarity(TfidfVectorizer(stop_words='english',ngram_range=(1,2),sublinear_tf=True).fit_transform(texts))
        matrix=.8*semantic+.2*lexical
        for i in range(len(articles)):
            for j in range(i+1,len(articles)):
                if not identity_check(articles[i],articles[j],float(semantic[i,j]),self.settings['maximum_publication_gap_hours'])['same_event_candidate']:matrix[i,j]=matrix[j,i]=0
        np.fill_diagonal(matrix,1)
        events=make_events(articles,cluster_labels(matrix,self.settings['selected_threshold']),matrix,'existing_V2_identity_complete_0.70_72h_title_only')
        self.event_sets[label]={'articles':articles,'events':events,'semantic':semantic}
        return events,matrix
    def cluster(self):
        os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
        from sentence_transformers import SentenceTransformer
        self.model=SentenceTransformer(str(self.root/'.venv/models/all-MiniLM-L6-v2'),device='cpu',local_files_only=True,trust_remote_code=False)
        self.cluster_comparison=[]
        for name,providers,old in [('newsapi_ai',['newsapi_ai'],False),('gnews',['gnews'],False),('combined',None,True),('existing_RSS_only',[],True)]:
            articles=self.article_models(providers,old);events,_=self.cluster_group(articles,name)
            self.cluster_comparison.append({'dataset':name,'input_article_count':len(articles),'source_count':len({a.source_id for a in articles}),'publisher_country_count':len({a.source_country for a in articles if a.source_country!='Unknown'}),'all_clusters':len(events),'multi_article_candidates':sum(e.article_count>=2 for e in events),'two_plus_country_candidates':sum(len(set(e.source_countries)-{'Unknown'})>=2 for e in events),'three_plus_country_candidates':sum(len(set(e.source_countries)-{'Unknown'})>=3 for e in events),'confirmed_independent_origins':None,'same_event_human_verified':False,'threshold':.70,'hours':72,'method':'V2 identity guard + .8 MiniLM/.2 TFIDF + complete linkage; title-only for comparable permission scope'})
        return pd.DataFrame(self.cluster_comparison)
    def expand(self):
        bundle=self.event_sets.get('combined',{});articles=bundle.get('articles',[]);events=bundle.get('events',[])
        targets=[e for e in prioritize_events(events,articles) if len(set(e.source_countries)-{'Unknown'})>=2][:3]
        for i,e in enumerate(targets):
            query=event_query(e,articles);self.expansions.append({'seed_event_id':e.event_id,**query,'identity_verification':'existing_V2_guard_applied_after_merge; candidate not human truth'})
            start=max(self.start.date().isoformat(),query['start_date']);end=min(self.now.date().isoformat(),query['end_date'])
            if start>end:continue
            ai=NewsApiAiClient.articles_params(start,end,count=10,keywords=None)
            ai.pop('keyword');ai.pop('keywordOper');ai['keyword']=query['representative_title'];ai['keywordLoc']='title'
            # Event query title is observed input, not an LLM-generated event.
            self.request('newsapi_ai','articles',ai,f'newsapi_expand_{i}',phase='expansion')
            q=query['representative_title'][:190];q=re.sub(r'[^\w\s]', ' ',q)
            self.request('gnews','articles',{'q':q,'lang':'en','max':10,'from':start+'T00:00:00Z','to':min(end+'T23:59:59Z',(self.now-timedelta(hours=12)).strftime('%Y-%m-%dT%H:%M:%SZ')),'sortby':'relevance'},f'gnews_expand_{i}',phase='expansion')
        # Use two remaining calls to investigate party-country sources rather than more copies of the representative headline.
        party_locations={'israel':'Israel','pakistan':'Pakistan','saudi':'Saudi_Arabia','iran':'Iran','lebanon':'Lebanon','yemen':'Yemen'}
        for e in targets[:2]:
            features=event_query(e,articles)
            actors=[a for a in features['actors'] if a in party_locations]
            missing=[a for a in actors if party_locations[a].replace('_',' ') not in e.source_countries]
            if not missing:continue
            party=missing[0];rid='newsapi_party_'+party
            if not any(x['request_id']==rid for x in self.log['requests']) and self.count('newsapi_ai')>=9:break
            params=NewsApiAiClient.articles_params(max(self.start.date().isoformat(),features['start_date']),min(self.now.date().isoformat(),features['end_date']),count=10,keywords=features['actors'][:2])
            params.update(keywordOper='and',keywordLoc='title',sourceLocationUri='http://en.wikipedia.org/wiki/'+party_locations[party])
            self.request('newsapi_ai','articles',params,rid,phase='expansion')
        # One bounded native event search, independently of local target discovery.
        if self.accounts.get('newsapi_ai',{}).get('authentication_success'):
            self.request('newsapi_ai','events',{'action':'getEvents','keyword':['Gaza','Iran','Yemen'],'keywordOper':'or','dateStart':self.start.date().isoformat(),'dateEnd':self.now.date().isoformat(),'lang':'eng','eventsCount':10,'eventsPage':1,'eventsSortBy':'date','resultType':'events'},'newsapi_native_events',phase='expansion')
        self.normalize()
        # Membership changes require recomputing identity, not appending topical search hits.
        self.cluster();self.save(self.out/'expansion_audit.json',{'queries':self.expansions,'native_events':self.native_events,'native_events_are_not_gold':True,'party_country_requests':[{'request_id':r['request_id'],'parameters':r['parameters'],'article_count':r.get('article_count')} for r in self.log['requests'] if r['request_id'].startswith('newsapi_party_')],'native_event_uri_count_on_API_articles':len({x['provider_event_uri'] for x in self.rows if x.get('provider_event_uri')}),'native_local_comparison':'native recent Gaza/Iran/Yemen events10 vs local metadata candidates; different queries, no accuracy claim or forced mapping'})
        return {'targets':len(targets),'new_provider_rows':sum(x['phase']=='expansion' for x in self.rows),'native_events':len(self.native_events)}
    def readiness(self):
        coverage=[];ready=[];all_events=[];lookup={x['article_id']:x for x in self.normalized}
        for label,bundle in self.event_sets.items():
            for event in bundle['events']:
                if event.article_count<2:continue
                members=[a for a in bundle['articles'] if a.article_id in event.article_ids];substantive=[lookup[a.article_id] for a in members if a.article_id in lookup and lookup[a.article_id]['local_analysis_ready']]
                origins={x['media_domain'] for x in substantive};countries={x['source_country'] for x in substantive if x['source_country']}
                record={'dataset':label,'event_id':event.event_id,'representative_title':event.representative_title,'article_count':event.article_count,'source_count':event.source_count,'country_count':len(set(event.source_countries)-{'Unknown'}),'substantive_evaluation_content_articles':len(substantive),'content_publisher_count':len(origins),'content_country_count':len(countries),'full_article_count':0,'confirmed_independent_origins':None,'independence_status':'unknown_syndication_not_double_counted_as_independent','event_identity_status':'metadata_supported_machine_candidate','research_content_usable':False}
                coverage.append(record)
                ready.append({'dataset':label,'event_id':event.event_id,'multi_source_headline_ready':event.source_count>=2,'multi_source_content_ready':len(origins)>=2,'multi_country_content_ready':len(countries)>=2,'content_readiness_scope':'private_API_evaluation_only; no claim level support verified','framing_analysis_ready':False,'factual_evidence_ready':False,'cross_verification_ready':False,'neutral_summary_ready':False,'reason':'Publisher rights/research scope, independent origins and statement support not established; no LLM analysis performed'})
                all_events.append(event.model_dump()|{'country_count':len(set(event.source_countries)-{'Unknown'}),'country_count_including_unknown_bucket':event.country_count,'dataset':label,'members':[{'article_id':a.article_id,'title':a.title,'source':a.source_name,'country':a.source_country,'url':a.url,'published_at':a.published_at.isoformat()} for a in members]})
        self.save(self.out/'discovered_events.json',all_events);self.csv(self.out/'event_content_coverage.csv',coverage);self.csv(self.out/'event_analysis_readiness.csv',ready);self.coverage=coverage;self.ready=ready
        return pd.DataFrame(coverage)
    def summary(self):
        result=[]
        for p in self.clients:
            rows=[x for x in self.rows if x['provider']==p];words=[x['content_quality']['word_count'] for x in rows]
            result.append({'provider':p,'auth_success':self.accounts.get(p,{}).get('authentication_success'),'collected_articles':len(rows),'sources':len({x['media_domain'] for x in rows}),'countries':len({x['source_country'] for x in rows if x['source_country']}),'relevant_in_window_articles':sum(x['in_rolling_7day_window'] and x['event_relevance_status'].startswith('topic_match') for x in rows),'relevant_country_count':len({x['source_country'] for x in rows if x['source_country'] and x['in_rolling_7day_window'] and x['event_relevance_status'].startswith('topic_match')}),'content_received':sum(x['content_received'] for x in rows),'descriptions':sum(x['content_quality'].get('description_present',False) for x in rows),'subtitles':sum(x['subtitle_present'] for x in rows),'quality_screen_passed':sum(x['content_quality_passed'] for x in rows),'local_evaluation_ready':sum(x['local_analysis_ready'] for x in rows),'opinion_analysis_rows':sum(x.get('article_type')=='opinion_analysis' for x in rows),'external_LLM_ready':0,'full_articles_confirmed':0,'word_mean':round(float(np.mean(words)),2) if words else None,'word_median':float(np.median(words)) if words else None,'api_calls':self.count(p),**{f'level_{n}':sum(x['content_quality']['content_level']==n for x in rows) for n in range(5)}})
        return pd.DataFrame(result)
    def finish(self):
        self.request('newsapi_ai','usage',{},'newsapi_usage_final_after_party_expansion')
        self.normalize();self.quality();self.permissions();self.readiness()
        result=self.summary();result.to_csv(self.eval/'api_comparison.csv',index=False,encoding='utf-8-sig')
        self.csv(self.eval/'source_coverage.csv',[{'provider':p,'source':s,'count':sum(x['provider']==p and x['media_name']==s for x in self.rows),'relevant_count':sum(x['provider']==p and x['media_name']==s and x['in_rolling_7day_window'] and x['event_relevance_status'].startswith('topic_match') for x in self.rows)} for p in self.clients for s in sorted({x['media_name'] for x in self.rows if x['provider']==p})])
        self.csv(self.eval/'country_coverage.csv',[{'provider':p,'publisher_country':c or 'Unknown','count':sum(x['provider']==p and (x['source_country'] or '')==c for x in self.rows),'relevant_count':sum(x['provider']==p and (x['source_country'] or '')==c and x['in_rolling_7day_window'] and x['event_relevance_status'].startswith('topic_match') for x in self.rows)} for p in self.clients for c in sorted({x['source_country'] or '' for x in self.rows if x['provider']==p})])
        self.csv(self.eval/'content_level_distribution.csv',[{'provider':p,'level':n,'count':sum(x['provider']==p and x['content_quality']['content_level']==n for x in self.rows)} for p in self.clients for n in range(5)])
        self.csv(self.eval/'event_coverage_comparison.csv',self.cluster_comparison)
        self.log.update(summary=result.to_dict('records'),clustering=self.cluster_comparison,expansion=self.expansions,elapsed_processing_seconds=round(time.perf_counter()-self.started,3),live_http_seconds=round(sum(x.get('elapsed_seconds',0) for x in self.log['requests']),3),raw_article_bodies_stored=0,external_LLM_transmissions=0,phase07_ready=False)
        costs={'newsapi_ai':{'calls':self.count('newsapi_ai'),'initial_usage':next(x.get('usage') for x in self.log['requests'] if x['request_id']=='preflight_newsapi_ai') if any(x['request_id']=='preflight_newsapi_ai' for x in self.log['requests']) else {'availableTokens':2000,'usedTokens':0},'final_usage':self.accounts.get('newsapi_ai',{}).get('usage'),'expected_article_search_tokens':sum(x['kind']=='articles' for x in self.log['requests'] if x['provider']=='newsapi_ai'),'expected_event_search_tokens':5*sum(x['kind']=='events' for x in self.log['requests'] if x['provider']=='newsapi_ai'),'actual_money_charge':'not_reported_by_API; no payment action; within_preflight_available_tokens'},'gnews':{'calls':self.count('gnews'),'plan':'unknown_no_education_entitlement_verified','actual_money_charge':'not_reported_by_API; no plan upgrade; bounded10requests'},'openai_calls':0,'tavily_calls':0,'automatic_retries':0}
        self.save(self.root/'outputs/logs'/f'news_api_usage_cost_{self.day}.json',costs);self.persist();return result
