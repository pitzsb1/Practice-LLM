"""Separate V2 collection, clustering audit and expansion experiment."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import json,os,time,hashlib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import AgglomerativeClustering
from dotenv import load_dotenv
from schemas.news_article import NewsArticle
from tools.latest_news_collector import LatestNewsCollector,deduplicate,metadata_canonical
from tools.rss_collector import parse_date
from tools.news_search import domain_allowed
from tools.tavily_search import safe_save,TavilyRestClient,TavilyBudget
from tools.event_evidence_collector import evidence_record,PublisherMetadataVerifier,extract_allowed
from agents.event_clustering import normalize_title,pair_evidence,make_events,cluster_labels
from agents.event_expansion import ExpansionBudget,event_query,identity_check,prioritize_events
from agents.event_ranking import rank_events,select_top_events


class DiscoveryV2(LatestNewsCollector):
    def article(self,row,source):
        item=super().article(row,source)
        if item and '/live-blog/' in item.url.lower():item.article_type='liveblog'
        if item and item.title.lower().endswith(' - analysis'):item.article_type='analysis'
        return item

    def __init__(self,root):
        self.root=Path(root);self.started=time.perf_counter();self.as_of=datetime.now(timezone.utc)
        self.day=self.as_of.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        self.old_day=sorted(p.name for p in(self.root/'data/raw/latest_news').iterdir()if(p/'articles_metadata.json').exists())[-1]
        self.old=self.root/'data/raw/latest_news'/self.old_day
        self.out=self.root/'data/raw/latest_news'/self.day/'v2';self.out.mkdir(parents=True,exist_ok=True)
        self.processed=self.root/'data/processed/latest_news'/self.day/'v2';self.processed.mkdir(parents=True,exist_ok=True)
        self.evaluation=self.root/'outputs/evaluation/event_discovery'/self.day/'v2';self.evaluation.mkdir(parents=True,exist_ok=True)
        context=self.out/'run_context.json'
        if context.exists():self.as_of=datetime.fromisoformat(json.loads(context.read_text())['as_of'])
        else:safe_save(context,{'as_of':self.as_of.isoformat(),'run_date':self.day})
        self.config=json.loads((self.root/'configs/media_sources_v2.json').read_text());self.settings=self.config['collection']|{'max_articles_per_source':50,'target_articles':120}
        self.sources=[s for s in self.config['sources']if s['enabled']and s['role']=='event_discovery']
        self.probes=json.loads((self.root/'outputs/logs/latest_news_v2_source_probe.json').read_text())
        for r in self.probes:
            if r['verified_collectible'] and not any(s['source_id']==r['source']['source_id']for s in self.sources):
                s=r['source']|{'enabled':True,'role':'event_discovery','selection_reason':'Official feed access and real dated items verified; politics/independence and full-content rights not assumed.'}
                self.sources.append(s)
        self.errors=[];self.articles=[];self.window_days=7;self.expansion_reason=None;self.expansion_records=[];self.evidence=[]
        self.budget=ExpansionBudget(self.out/'api_ledger.json')
        self.old_articles=[NewsArticle.model_validate(r)for r in json.loads((self.old/'articles_metadata.json').read_text())]
        self.old_events=json.loads((self.root/'data/processed/latest_news'/self.old_day/'event_clusters.json').read_text())
        self.head=PublisherMetadataVerifier(self.out/'publisher_metadata_checks.json')
        safe_save(self.out/'media_sources.json',{'sources':self.sources,'research_exclusions':[{'source':'Guardian','reason':'automated AI use restricted by terms','evidence_url':'https://www.theguardian.com/help/terms-of-service'},
            {'source':'ABC Australia','reason':'RSS discontinued; no new source added','evidence_url':'https://help.abc.net.au/hc/en-us/articles/6147104938383-Why-are-RSS-feeds-no-longer-being-updated'},
            {'source':'The National','reason':'No collectible RSS/list metadata confirmed'}]})

    def collect_more(self):
        by_id={s['source_id']:s for s in self.sources}
        official=json.loads((self.old/'official_metadata_checkpoint.json').read_text())
        records=official+[r['result']for r in self.probes if r['verified_collectible']]
        rows=list(self.old_articles)
        for record in records:
            for row in record['rows']:
                source=by_id[record['source_id']]
                item=self.article(row,source)
                if item:rows.append(item)
        rows=deduplicate(rows)
        def choose(days):
            selected=[];counts={}
            for a in sorted(rows,key=lambda a:a.published_at or datetime.min.replace(tzinfo=timezone.utc),reverse=True):
                if not a.published_at or not self.as_of-timedelta(days=days)<=a.published_at<=self.as_of:continue
                if not a.relevance_status.startswith('matched') or a.article_type in self.settings['excluded_article_types']:continue
                if counts.get(a.source_id,0)>=50:continue
                counts[a.source_id]=counts.get(a.source_id,0)+1;selected.append(a)
            return selected
        self.articles=choose(7);seven=len(self.articles)
        if seven<100:
            self.window_days=30;self.expansion_reason=f'7-day metadata {seven} below initial goal 100; reuse dated feeds up to 30 days, no inferred archive coverage.'
            self.articles=choose(30)
        self.clean=[a for a in self.articles if a.date_verified]
        safe_save(self.out/'articles_metadata.json',[a.model_dump(mode='json')for a in self.articles])
        self.table().to_csv(self.out/'articles_metadata.csv',index=False)
        safe_save(self.out/'collection_errors.json',self.errors)
        return self.table()

    def embed(self):
        os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
        from sentence_transformers import SentenceTransformer
        self.model=SentenceTransformer(str(self.root/'.venv/models/all-MiniLM-L6-v2'),device='cpu',local_files_only=True,trust_remote_code=False)
        texts=[normalize_title(a.title)+(' '+a.description if a.description else'')for a in self.clean]
        self.vectors=self.model.encode(texts,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)
        self.semantic=np.clip(self.vectors@self.vectors.T,0,1)
        self.tfidf=TfidfVectorizer(stop_words='english',ngram_range=(1,2),sublinear_tf=True)
        self.lexical=cosine_similarity(self.tfidf.fit_transform(texts))
        return {'articles':len(self.clean),'embedding_shape':list(self.vectors.shape),'external_api_requests':0}

    def matrix(self,method,hours):
        if method=='tfidf':matrix=self.lexical.copy()
        elif method=='semantic':matrix=self.semantic.copy()
        else:matrix=.8*self.semantic+.2*self.lexical
        for i in range(len(self.clean)):
            for j in range(i+1,len(self.clean)):
                a,b=self.clean[i],self.clean[j];gap=abs((a.published_at-b.published_at).total_seconds())/3600
                allowed=gap<=hours
                if method=='minilm_v1':
                    # Reproduce V1 guard separately; vary its date window only.
                    proof=pair_evidence(a,b.model_copy(update={'published_at':a.published_at}),float(self.semantic[i,j]))
                    allowed=allowed and proof['eligible']
                elif method=='semantic_elements':allowed=identity_check(a,b,float(self.semantic[i,j]),hours)['same_event_candidate']
                if not allowed:matrix[i,j]=matrix[j,i]=0
        np.fill_diagonal(matrix,1);return matrix

    def compare(self):
        results=[];self.matrices={}
        for method in('tfidf','minilm_v1','semantic','semantic_elements'):
            for hours in(24,48,72,168):
                matrix=self.matrix(method,hours);self.matrices[(method,hours)]=matrix
                thresholds=[.25,.35,.45,.55,.70]if method=='tfidf'else[.60,.65,.70,.75,.80]
                for t in thresholds:
                    labels=cluster_labels(matrix,t);events=make_events(self.clean,labels,matrix,method)
                    results.append({'method':method,'hours':hours,'threshold':t,'linkage':'complete','clusters':len(events),
                        'singletons':sum(e.article_count==1 for e in events),'cross_country':sum(e.country_count>=2 for e in events),
                        'tier_a':sum(e.tier=='A'for e in events),'tier_b':sum(e.tier=='B'for e in events),'gold_metrics':None})
                # Average-linkage stress test: exposes chaining, not selected solely for more clusters.
                labels=AgglomerativeClustering(n_clusters=None,metric='precomputed',linkage='average',distance_threshold=.30).fit_predict(np.clip(1-matrix,0,1))
                events=make_events(self.clean,labels,matrix,method)
                results.append({'method':method,'hours':hours,'threshold':.70,'linkage':'average','clusters':len(events),'singletons':sum(e.article_count==1 for e in events),
                    'cross_country':sum(e.country_count>=2 for e in events),'tier_a':sum(e.tier=='A'for e in events),'tier_b':sum(e.tier=='B'for e in events),'gold_metrics':None})
        self.grid=pd.DataFrame(results);self.grid.to_csv(self.evaluation/'clustering_comparison.csv',index=False)
        return self.grid

    def audit_singletons(self):
        original=[NewsArticle.model_validate(r)for r in json.loads((self.root/'data/processed/latest_news'/self.old_day/'articles_cleaned.json').read_text())]
        vectors=self.model.encode([normalize_title(a.title)+(' '+a.description if a.description else'')for a in original],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)
        similarity=np.clip(vectors@vectors.T,0,1)
        singleton_ids={e['article_ids'][0]for e in self.old_events if e['article_count']==1}
        audit=[]
        for i,a in enumerate(original):
            if a.article_id not in singleton_ids:continue
            j=max((j for j in range(len(original))if j!=i),key=lambda j:similarity[i,j]);b=original[j]
            proof=pair_evidence(a,b,float(similarity[i,j]))
            audit.append({'article_id':a.article_id,'title':a.title,'url':a.url,'nearest_title':b.title,'nearest_url':b.url,'semantic_similarity':float(similarity[i,j]),
                'hours_apart':proof['hours_apart'],'v1_guard_eligible':proof['eligible'],'v1_guard_details':json.dumps(proof),
                'review_label':None,'reviewer':None,'review_note':'Investigate truncation, date, actor/action rules, threshold and linkage; similarity is not gold identity.'})
        pd.DataFrame(audit).to_csv(self.evaluation/'v1_singleton_audit.csv',index=False)
        # Real candidate pairs for manual review, including near misses and dangerous topic-only matches.
        pairs=sorted([(i,j)for i in range(len(self.clean))for j in range(i+1,len(self.clean))],key=lambda ij:self.semantic[ij],reverse=True)[:100]
        self.review=pd.DataFrame([{'article_id_a':self.clean[i].article_id,'article_id_b':self.clean[j].article_id,'title_a':self.clean[i].title,'title_b':self.clean[j].title,
            'url_a':self.clean[i].url,'url_b':self.clean[j].url,'country_a':self.clean[i].source_country,'country_b':self.clean[j].source_country,
            'semantic_similarity':float(self.semantic[i,j]),'identity_guard':json.dumps(identity_check(self.clean[i],self.clean[j],float(self.semantic[i,j]))),
            'review_label':None,'reviewer':None}for i,j in pairs])
        self.review.to_csv(self.evaluation/'clustering_review_samples.csv',index=False)
        return pd.DataFrame(audit)

    def choose(self,threshold=.70,hours=72):
        self.selected_threshold=threshold;self.selected_hours=hours
        self.selected_matrix=self.matrices[('semantic_elements',hours)]
        self.events=make_events(self.clean,cluster_labels(self.selected_matrix,threshold),self.selected_matrix,'semantic_elements_complete_v2')
        return self.members()

    def members(self):
        by_id={a.article_id:a for a in self.clean}
        return pd.DataFrame([{'event_id':e.event_id,'representative_title':e.representative_title,'tier':e.tier,'country_count':e.country_count,
            'title':by_id[i].title,'source':by_id[i].source_name,'country':by_id[i].source_country,'url':by_id[i].url,'published_at':by_id[i].published_at.isoformat()}for e in self.events for i in e.article_ids])

    def select_expansion(self):
        prior_top=json.loads((self.root/'data/processed/latest_news'/self.old_day/'top_events.json').read_text())
        preferred=prior_top[0]['article_ids']if prior_top else[]
        self.targets=prioritize_events(self.events,self.clean,preferred)[:2]
        queries=[{'event_id':e.event_id,**event_query(e,self.clean)}for e in self.targets]
        safe_save(self.out/'expansion_queries.json',queries)
        return queries

    def expand(self):
        load_dotenv(self.root/'.env',override=False)
        client=TavilyRestClient(os.environ.get('TAVILY_API_KEY'));usage=client.usage();guard=TavilyBudget.free_guard(usage,reserve=12)
        safe_save(self.out/'api_quota_preflight.json',{'usage':usage,'guard':guard,'expected_search_credits_max':10,'extract_credits_reserve':2})
        if not guard['allowed']:raise RuntimeError('Confirmed free quota insufficient; no paid operation authorized')
        # Include party-country publishers and separate official announcements; never treat agencies as media.
        extra=[{'source_id':'saudi_spa','name':'Saudi Press Agency','country':'Saudi Arabia','domain':'spa.gov.sa','source_type':'official_statement','homepage':'https://www.spa.gov.sa/','rss_description_permission':'unknown'},
            {'source_id':'pakistan_mofa','name':'Pakistan Ministry of Foreign Affairs','country':'Pakistan','domain':'mofa.gov.pk','source_type':'official_statement','homepage':'https://mofa.gov.pk/','rss_description_permission':'unknown'}]
        sources=self.sources+extra
        tested=[]
        for target in self.targets:
            query=event_query(target,self.clean);members=[a for a in self.clean if a.article_id in target.article_ids]
            covered={a.source_country for a in members}
            priority=['arab','hurriyet','france24','dw','jpost','saudi_spa','pakistan_mofa']
            wanted=sorted([s for s in sources if s['country']not in covered],key=lambda s:priority.index(s['source_id'])if s['source_id']in priority else 99)
            for source in wanted[:8 if target==self.targets[0]else 2]:
                if len(tested)>=10:break
                params={'query':query['query'],'topic':'news'if source['source_type']!='official_statement'else'general','search_depth':'basic',
                    'auto_parameters':False,'include_domains':[source['domain']],'include_domains_mode':'restrict','max_results':5,
                    'start_date':query['start_date'],'end_date':min(datetime.fromisoformat(query['end_date']).date(),self.as_of.date()).isoformat(),
                    'include_raw_content':False,'include_answer':False,'include_published_date':True,'include_usage':True}
                def consume(data):
                    rows=[]
                    for r in data.get('results',[])[:5]:
                        date,tz=parse_date(r.get('published_date'))
                        rows.append({'title':r.get('title'),'url':r.get('url'),'published_at':date,'date_verified':False,'date_basis':'Tavily_date_unverified','timezone_basis':tz,
                            'collection_method':'event_expansion_tavily','description':None})
                    return {'rows':rows}
                key=target.event_id+':'+source['source_id']
                record=self.budget.run('search',key,params,lambda:client.post_metadata('search',params,consume))
                tested.append(record)
                for row in(record.get('metadata')or{}).get('rows',[]):
                    if not row.get('title')or not domain_allowed(row.get('url')or'',source['domain']):continue
                    candidate=self.article(row,source)
                    if candidate is None:continue
                    existing=next((a for a in self.clean if a.canonical_url==candidate.canonical_url),None)
                    if existing:candidate=existing
                    else:
                        preliminary=self.model.encode([normalize_title(candidate.title),normalize_title(target.representative_title)],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)
                        pre_score=float(np.clip(preliminary[0]@preliminary[1],0,1))
                        head=self.head.verify(candidate.url,source['domain']) if pre_score>=.70 and len(self.head.records)<20 else {}
                        date,tz_basis=parse_date(head.get('published_at'),source.get('timezone'))
                        if date:
                            candidate=candidate.model_copy(update={'published_at':datetime.fromisoformat(date),'date_verified':True,'date_basis':'publisher_head_datePublished','timezone_basis':tz_basis})
                    vec=self.model.encode([normalize_title(candidate.title)],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)[0]
                    proofs=[]
                    for seed in members:
                        seedvec=self.model.encode([normalize_title(seed.title)],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)[0]
                        semantic=float(np.clip(seedvec@vec,0,1))
                        lexical=float(cosine_similarity(self.tfidf.transform([normalize_title(seed.title)]),self.tfidf.transform([normalize_title(candidate.title)]))[0,0])
                        proof=identity_check(seed,candidate,semantic,168)
                        proof['combined_similarity']=.8*semantic+.2*lexical
                        proof['same_event_candidate']=proof['same_event_candidate']and proof['combined_similarity']>=self.selected_threshold
                        proofs.append(proof)
                    accepted=bool(proofs and all(p['same_event_candidate']for p in proofs))and candidate.published_at<=self.as_of
                    self.expansion_records.append({'event_id':target.event_id,'source':source['name'],'source_type':source['source_type'],'article':candidate.model_dump(mode='json'),
                        'identity_checks':proofs,'accepted':accepted,'is_new_url':not any(a.canonical_url==candidate.canonical_url for a in self.articles)})
        safe_save(self.out/'expansion_search_results.json',tested)
        safe_save(self.out/'expansion_candidates.json',self.expansion_records)
        return pd.DataFrame([{'source':r['source'],'title':r['article']['title'],'url':r['article']['url'],'date_verified':r['article']['date_verified'],'accepted':r['accepted'],'is_new_url':r['is_new_url']}for r in self.expansion_records])

    def apply_expansion(self):
        self.official_statements=[]
        for record in self.expansion_records:
            if not record['accepted']:continue
            a=NewsArticle.model_validate(record['article']);target=next(e for e in self.events if e.event_id==record['event_id'])
            if a.source_type=='official_statement':
                self.official_statements.append(record)
                continue
            # Preserve complete-pair event checks after incremental expansion as well.
            current=[x for x in self.clean if x.article_id in target.article_ids]
            vecs=self.model.encode([normalize_title(a.title)]+[normalize_title(x.title)for x in current],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)
            pair_lex=cosine_similarity(self.tfidf.transform([normalize_title(a.title)]),self.tfidf.transform([normalize_title(x.title)for x in current]))[0]
            if not all(identity_check(seed,a,float(np.clip(vecs[0]@vecs[i+1],0,1)),168)['same_event_candidate']and .8*float(np.clip(vecs[0]@vecs[i+1],0,1))+.2*pair_lex[i]>=self.selected_threshold for i,seed in enumerate(current)):
                record['accepted']=False;record['final_reason']='incremental_complete_pair_check_failed';continue
            other=next((e for e in self.events if e.event_id!=target.event_id and a.article_id in e.article_ids),None)
            if other and other.article_count>1:
                record['accepted']=False;record['final_reason']='belongs_to_other_non_singleton_event_review_required';continue
            if other:self.events.remove(other)
            if not any(x.article_id==a.article_id for x in self.clean):self.clean.append(a)
            if not any(x.article_id==a.article_id for x in self.articles):self.articles.append(a)
            if a.article_id not in target.article_ids:target.article_ids.append(a.article_id)
            members=[x for x in self.clean if x.article_id in target.article_ids]
            target.article_count=len(members);target.source_count=len({x.source_id for x in members});target.source_countries=sorted({x.source_country for x in members});target.country_count=len(target.source_countries)
            target.tier='A'if target.country_count>=3 else'B'if target.country_count==2 else'C'
            vectors=self.model.encode([normalize_title(x.title)for x in members],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)
            sem=np.clip(vectors@vectors.T,0,1);lex=cosine_similarity(self.tfidf.transform([normalize_title(x.title)for x in members]));combined=.8*sem+.2*lex
            target.similarity_score=float(np.mean([combined[i,j]for i in range(len(members))for j in range(i+1,len(members))]))if len(members)>1 else 0
            target.known_wire_origin_count=len({x.wire_service for x in members if x.wire_service})
        self.evidence=[evidence_record(a)for a in self.articles]
        safe_save(self.out/'evidence_status.json',self.evidence)
        safe_save(self.out/'official_statements.json',self.official_statements)
        safe_save(self.out/'expansion_candidates.json',self.expansion_records)
        safe_save(self.out/'extract_decision.json',{'extract_requests':0,'reason':'No confirmed full-body access/processing/storage license; metadata head checks and scoped RSS excerpts only',
            'openai_requests':0,'body_text_sent_to_llm':False})
        return pd.DataFrame(self.evidence)

    def rank_and_save(self):
        self.rankings=rank_events(self.events,self.clean,self.as_of);self.top=select_top_events(self.rankings)
        safe_save(self.processed/'articles_cleaned.json',[a.model_dump(mode='json')for a in self.clean])
        safe_save(self.processed/'event_clusters.json',[e.model_dump()for e in self.events]);safe_save(self.processed/'top_events.json',self.top)
        self.rankings.to_csv(self.processed/'event_rankings.csv',index=False);self.members().to_csv(self.processed/'event_members.csv',index=False)
        ledger=json.loads(self.budget.path.read_text())if self.budget.path.exists()else[]
        v1log=json.loads((self.root/'outputs/logs'/f'latest_news_collection_{self.old_day}.json').read_text());v1event=json.loads((self.root/'outputs/logs'/f'event_discovery_{self.old_day}.json').read_text())
        metrics={'article_count':len(self.articles),'date_verified_count':sum(a.date_verified for a in self.articles),'source_count':len({a.source_id for a in self.articles}),
            'country_count':len({a.source_country for a in self.articles}),'cross_country_clusters':sum(e.country_count>=2 for e in self.events),
            'tier_a':sum(e.tier=='A'for e in self.events),'tier_b':sum(e.tier=='B'for e in self.events),'singletons':sum(e.article_count==1 for e in self.events),
            'expansion_added_articles':len({r['article']['canonical_url']for r in self.expansion_records if r['accepted']and r['is_new_url']}),
            'excerpt_usable_articles':sum(e['excerpt_content_analysis_usable']for e in self.evidence),'full_text_available_articles':0,'analysis_ready_events':0,
            'tavily_search_requests':sum(r['kind']=='search'for r in ledger),'tavily_extract_requests':sum(r['kind']=='extract'for r in ledger),'openai_requests':0,
            'reported_credits':sum(((r.get('metadata')or{}).get('usage')or{}).get('credits',0)for r in ledger),'elapsed_seconds':round(time.perf_counter()-self.started,3),
            'api_elapsed_seconds':round(sum((r.get('metadata')or{}).get('elapsed_seconds',0)for r in ledger),3),
            'timing_scope':'elapsed_seconds is current execution, potentially cached; api_elapsed_seconds totals original persisted HTTP API attempts. Do not compare cached execution with V1 live calls as speed improvement.',
            'selected_threshold':self.selected_threshold,'selected_hours':self.selected_hours,'as_of':self.as_of.isoformat(),'window_days':self.window_days,'expansion_reason':self.expansion_reason,
            'automatic_retries':0,'human_gold_labels':False,'independence':'unknown; explicit wire annotations only, official announcements counted separately from news',
            'scope':'metadata event candidates; excerpt use only within scoped RSS permission; no full framing/fact analysis'}
        old={'article_count':v1log['article_count'],'date_verified_count':v1log['date_verified_count'],'source_count':v1log['source_count'],'country_count':len(v1log['countries']),
            'cross_country_clusters':v1event['cross_country_clusters'],'tier_a':v1event['tier_a_count'],'tier_b':1,'singletons':44,'expansion_added_articles':0,
            'excerpt_usable_articles':sum(bool(a.description)for a in self.old_articles),'full_text_available_articles':0,'analysis_ready_events':0,'tavily_search_requests':v1log['tavily_requests'],
            'tavily_extract_requests':0,'openai_requests':0,'reported_credits':v1log['reported_credits'],'elapsed_seconds':v1log.get('notebook_execution_seconds_including_plots',v1log['elapsed_seconds'])+v1event.get('notebook_execution_seconds_including_plots',v1event['elapsed_seconds'])}
        comparison=pd.DataFrame([{'metric':k,'v1':v,'v2':metrics.get(k)}for k,v in old.items()]);comparison.to_csv(self.evaluation/'v1_v2_comparison.csv',index=False)
        safe_save(self.root/'outputs/logs'/f'event_discovery_v2_{self.day}.json',metrics)
        pd.DataFrame([a.model_dump(mode='json')for a in self.articles]).to_csv(self.out/'articles_metadata_final.csv',index=False)
        safe_save(self.out/'articles_metadata_final.json',[a.model_dump(mode='json')for a in self.articles])
        pd.DataFrame([{'source_name':s['name'],'country':s['country'],'article_count':sum(a.source_id==s['source_id']for a in self.articles),
            'date_verified_count':sum(a.source_id==s['source_id']and a.date_verified for a in self.articles)}for s in self.sources]).to_csv(self.out/'source_collection_summary.csv',index=False)
        safe_save(self.out/'permission_review.json',{'sources':[{'source_id':s['source_id'],'political_orientation':s.get('political_orientation','unknown'),
            'editorial_independence':s.get('editorial_independence','unknown'),'source_type':s['source_type'],
            'permission_evidence_url':s.get('terms_url')or s['homepage'],'rss_description_permission':s.get('rss_description_permission','unknown'),
            'full_text_processing_permission':'unknown','external_api_permission':'unknown'}for s in self.sources],
            'excluded_guardian':'Official terms prohibit unlicensed automated AI/data-mining use; not used for embeddings or event discovery.'})
        return comparison
