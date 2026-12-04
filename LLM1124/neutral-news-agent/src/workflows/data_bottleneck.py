"""Phase 12.3.1 scoped article retrieval. Provider bodies remain in memory."""
from collections import Counter
from datetime import date, timedelta
import json

from agents.content_framing_analysis import analyze_local, permission_satisfied
from tools.cross_verification_evidence import article_record, unpack_details
from tools.news_content_quality import assess
from tools.newsapi_ai_client import NewsApiAiClient
from workflows.multi_source import MultiSourcePipeline, article_permissions, press_policy

CAPS={'newsapi_ai':10,'openai':10,'gnews':0,'tavily':0}
TEXT_EVIDENCE={'LEAD_ONLY','PARTIAL_ARTICLE','FULL_ARTICLE'}


def detail_params(uris):
    return {'action':'getArticle','articleUri':list(dict.fromkeys(uris))[:5],
            'resultType':'info','infoArticleBodyLen':-1,'includeArticleAuthors':True,
            'includeSourceLocation':True,'includeArticleOriginalArticle':True}


def content_scope(article, quality):
    if quality['content_received']:
        if quality.get('full_article_verified') and not quality['truncation_marker']:
            return 'FULL_ARTICLE'
        return 'PARTIAL_ARTICLE' if quality['word_count']>=25 else 'LEAD_ONLY'
    if article.get('description'):
        return 'HEADLINE_AND_RSS_DESCRIPTION'
    if article.get('subtitle'):
        return 'HEADLINE_AND_SUBTITLE'
    return 'HEADLINE_ONLY'


def rights_for(direct, provider_policy, acknowledged, publisher=None):
    unknown='unknown'
    if provider_policy:
        temporary=provider_policy.get('temporary_processing_permission',unknown)
        return {'access':'allowed' if acknowledged else unknown,
                'temporary_local':temporary,'local_evaluation':acknowledged and
                    permission_satisfied(provider_policy,'temporary_processing_permission'),
                'raw_storage':provider_policy.get('raw_storage_permission',unknown),
                'external_llm':unknown,
                'derived_storage':provider_policy.get('derived_output_storage_permission',unknown),
                'brief_display':unknown,'excerpt_display':unknown,'link_display':unknown}
    publisher=publisher or {}
    return {'access':'allowed','temporary_local':publisher.get('local_processing_allowed',unknown),
            'local_evaluation':False,'raw_storage':publisher.get('raw_storage_allowed',unknown),
            'external_llm':publisher.get('external_llm_processing_allowed',unknown),
            'derived_storage':publisher.get('derived_output_allowed',unknown),
            'brief_display':publisher.get('local_display_allowed',unknown)
                if publisher.get('derived_output_allowed')=='allowed' else unknown,
            'excerpt_display':publisher.get('excerpt_display_allowed',unknown),
            'link_display':'allowed' if direct['link'] else unknown}


class BottleneckPipeline(MultiSourcePipeline):
    def __init__(self,*args,targeted=False,**kwargs):
        super().__init__(*args,**kwargs)
        self.targeted=targeted
        self.detail_attempted=False
        self.diagnostics={}
        self.detail_info={}
        self.private_frames={}
        self.scope={}
        self.provider_authors={}
        self.track_b=[]

    def collect_targeted(self):
        log=json.loads((self.root/'outputs/logs/multi_source_verification_run.json').read_text())
        folder=self.root/'data/processed/multi_source_verification'/log['data_day']/log['summary']['run_id']
        saved=json.loads((folder/'retrieved_articles.json').read_text())
        selected=json.loads((folder/'selected_events.json').read_text())
        identities=json.loads((folder/'event_identity_results.json').read_text())
        candidates={a['article_id']:a for a in saved if a['collection_method']=='newsapi_ai'}
        event=next((e for e in selected if e['in_depth']),None)
        anchors=Counter(x for a in identities if a.get('same_event_candidate') for x in a.get('shared_actors',[]))
        places=Counter(x for a in identities if a.get('same_event_candidate') for x in a.get('shared_places',[]))
        terms=list(dict.fromkeys([*(x for x,_ in anchors.most_common(2)),*(x for x,_ in places.most_common(2))]))[:3]
        if not event or not candidates or not terms:
            raise ValueError('archived_search_anchors_unavailable')
        # Match the same canonical IDs. The archived evaluation excluded raw bodies and provider URIs.
        self.news.work.update(as_of=self.now,providers={})
        quota=self.news.provider('usage',{})
        available, used=quota.get('availableTokens'),quota.get('usedTokens')
        self.news.work['quota_before']={'available':available,'used':used}
        self.news.work['remaining']=max(0,available-used) if available==2000 and isinstance(used,int) else 0
        previous=self.news.phase_file('framing_comparison','article_metadata.json')
        self.news.work['policy']=next((a['phase07_permissions'] for a in previous if a.get('provider')=='newsapi_ai'
                                        and a['phase07_permissions'].get('private_evaluation_conditions_satisfied')), {})
        day=date.fromisoformat(event['event_date'])
        params=NewsApiAiClient.articles_params((day-timedelta(days=2)).isoformat(),
            min(day+timedelta(days=2),self.now.date()).isoformat(),count=60,keywords=terms)
        params.update(articlesArticleBodyLen=-1,keywordLoc='title',keywordOper='and')
        response=self.news.provider('articles',params) if self.news.work['policy'] else {}
        found=self.news.ingest(response,include_bodies=False)
        raw={str(a.get('uri')):a for a in response.get('articles',{}).get('results',[])}
        self.rows=[a.model_dump(mode='json') for a in found if a.article_id in candidates]
        self.focus=event
        self.audit_articles={r['article_id']:candidates[r['article_id']] for r in self.rows}
        self.retrieve_details(raw)
        self.content_validation()
        self.analysis()
        self.framing()
        self.verification()
        return {'archive_candidate_count':len(candidates),'matched_archive_ids':len(self.rows),
                'selected_event_id':event['event_id']}

    def retrieve_details(self, search_documents=None):
        if self.detail_attempted:
            return
        provider=self.news.work.get('providers',{})
        items=[(r,provider[r['canonical_url']]) for r in self.rows
               if r['article_id'] in self.audit_articles and r['canonical_url'] in provider]
        # Prioritize distinct outlets, then fill the batch, maintaining the documented five-item cap.
        counts=Counter()
        diverse=[]
        for row,meta in items:
            name=row['source_name']
            diverse.append((counts[name],row,meta))
            counts[name]+=1
        chosen=sorted(diverse,key=lambda item:item[0])[:5]
        if not chosen:
            return
        self.detail_attempted=True
        response=self.news.provider('details',detail_params(meta['provider_article_id'] for _,_,meta in chosen))
        articles=unpack_details(response)
        for _,row,meta in chosen:
            uri=meta['provider_article_id']
            source=(search_documents or {}).get(uri,{})
            document=articles.get(uri)
            aid=row['article_id']
            self.detail_info[aid]={'article_id':aid,'searched_body_words':len(source.get('body','').split())
                if isinstance(source.get('body'),str) else 0,'detail_returned':document is not None,
                'detail_response_received':bool(response),'body_words':0,'scope':'HEADLINE_ONLY',
                'body_field_present':False,'truncated':None,'article_id_found':True}
            info=self.detail_info[aid]
            if document is None:
                info['reason']='detail_record_missing' if response else 'detail_unavailable'
                continue
            body=document.get('body')
            info['body_field_present']='body' in document
            if not isinstance(body,str) or not body.strip():
                info['reason']='body_field_invalid' if body is not None and not isinstance(body,str) else 'body_missing'
                continue
            check=article_record(meta,document)
            quality=check['quality']
            scope=content_scope(document,quality) if quality['content_received'] else 'HEADLINE_ONLY'
            info.update(body_words=quality['word_count'],scope=scope,truncated=quality['truncation_marker'],
                        metadata_identity=check['version']['metadata_identity_match'],quality=quality['content_quality_passed'])
            info['reason']=('detail_identity_mismatch' if not info['metadata_identity'] else 'article_length_below_threshold'
                if quality['word_count']<25 else 'content_quality_rejected' if not info['quality'] else 'validated')
            if check['eligible']:
                self.detail_info[aid]['eligible_private']=True
                self.content[aid]=(row,check['text'],{'external':False,'derived':False,'local':True,'link':False})
                self.provider_authors[aid]=check['authors']
                self.scope[aid]=scope

    def content_validation(self):
        self.retrieve_details()
        super().content_validation()
        provider=self.news.work.get('providers',{})
        quota=self.news.work.get('quota_before',{})
        for row in self.rows:
            aid=row['article_id']
            if aid not in self.audit_articles:
                continue
            meta=provider.get(row['canonical_url'])
            is_provider=row['collection_method']=='newsapi_ai'
            policy=(meta or {}).get('phase07_permissions') or (self.news.work.get('policy') if is_provider else None)
            permission=rights_for(article_permissions(row,self.policies),policy,quota.get('available')==2000,press_policy(row,self.policies))
            detail=self.detail_info.get(aid,{})
            direct=article_permissions(row,self.policies)
            if not is_provider and direct['local'] and aid not in self.content:
                self.content[aid]=(row,row['title'],direct)
                self.scope[aid]='HEADLINE_ONLY'
            scope=detail.get('scope') or ('HEADLINE_AND_RSS_DESCRIPTION' if row.get('description') else 'HEADLINE_ONLY')
            self.scope.setdefault(aid,scope)
            reason=detail.get('reason') or ('detail_not_requested' if meta else 'provider_id_missing'
                    if is_provider else 'temporary_processing_permission_unknown' if aid not in self.content else 'validated')
            if reason=='validated' and is_provider and not permission['local_evaluation']:
                reason='private_evaluation_not_authorized'
            elif reason=='validated' and is_provider:
                reason='derived_public_display_unknown'
            self.diagnostics[aid]={'article_id':aid,'outlet':row['source_name'],'country':row['source_country'],
                'metadata_retrieved':True,'article_id_found':bool(meta and meta.get('provider_article_id')),
                'title_found':bool(row['title']),'subtitle_found':bool(row.get('subtitle')),
                'rss_description_found':bool(row.get('description')),'lead_found':scope in TEXT_EVIDENCE,
                'partial_body_found':scope=='PARTIAL_ARTICLE','full_body_found':scope=='FULL_ARTICLE',
                'scope':scope,'permissions':permission,'evidence_card_eligible':aid in self.content and scope in TEXT_EVIDENCE,
                'analysis_executed':False,'first_block':reason,'detail':detail}
        self.multi['content_validation']=list(self.diagnostics.values())
        return len(self.content)

    def analysis(self):
        super().analysis()
        for aid,(row,text,permissions) in self.content.items():
            if aid in self.frames or aid in self.private_frames:
                continue
            diagnostic=self.diagnostics[aid]
            if not (diagnostic['permissions']['local_evaluation'] or permissions['local']):
                continue
            meta={'article_id':aid,'media_name':row['source_name'],'source_country':row['source_country'],
                  'url':row['canonical_url'],'title':row['title'],'published_at':row['published_at']}
            result=analyze_local(meta,text,self.focus|{'representative_title':self.focus.get('title',row['title'])},
                                 {'temporary_processing_permission':'allowed'},self.now.isoformat())
            self.private_frames[aid]=result
        for aid in self.frames.keys() | self.private_frames.keys():
            self.diagnostics[aid]['analysis_executed']=True
        return len(self.frames)+len(self.private_frames)

    def verification(self):
        # Headline framing never enters the factual track. Restricted inputs use
        # Phase 08 in the evaluator workspace and export only counts and status.
        original_frames=self.frames
        original_content=self.content
        self.frames={aid:r for aid,r in (self.frames|self.private_frames).items() if self.scope.get(aid) in TEXT_EVIDENCE}
        self.content={aid:t for aid,t in self.content.items() if self.scope.get(aid) in TEXT_EVIDENCE}
        try:
            super().verification()
            restricted=set(self.private_frames)
            safe=[]
            for verdict in self.verdicts:
                links=[r for r in self.relations if r.statement_id==verdict['statement_id']]
                safe.append({'verification_status':verdict['verification_status'],
                             'independent_origins':verdict['confirmed_independent_origin_count'],
                             'supporting_relations':sum(x.relation=='supports' for x in links)})
            self.track_b=safe
            self.private_origin_counts=Counter()
            from workflows.multi_source import origin_for
            for aid,authors in self.provider_authors.items():
                if aid in self.content:
                    row,text,_=self.content[aid]
                    origin=origin_for(row,text,authors)
                    self.private_origin_counts[origin['origin_id'] if origin['origin_identity_confirmed'] else 'unknown']+=1
            self.frames={aid:r for aid,r in self.frames.items() if aid not in restricted}
            self.content={aid:r for aid,r in self.content.items() if aid not in restricted}
            super().verification()
        finally:
            self.frames=original_frames
            self.content=original_content
        return len(self.track_b)

    def outputs(self):
        private=[{'article_id':aid,'outlet':self.diagnostics[aid]['outlet'],'scope':self.scope.get(aid),
                  'engine':'B_local_rules','visibility':'private_provider_evaluation',
                  'frame_counts':result.frame_signal_counts,'statement_count':len(result.statements)}
                 for aid,result in self.private_frames.items()]
        public=[r|{'scope':self.scope.get(r['article_id'],r['scope'])} for r in self.multi['media_comparison']]
        diagnostics=list(self.diagnostics.values())
        return {'article_stage_diagnostics':diagnostics,'retrieval_comparison':list(self.detail_info.values()),
                'content_availability':[{'article_id':r['article_id'],'scope':r['scope']} for r in diagnostics],
                'permission_matrix':[{'article_id':r['article_id'],**r['permissions']} for r in diagnostics],
                'track_a_results':public+private,'track_b_results':self.track_b,
                'media_comparison':public,'verification_results':self.track_b,
                'publication_results':self.multi['publication_results']}


def run_bottleneck(root,progress=None,*,targeted=False):
    from pathlib import Path
    from time import perf_counter
    from zoneinfo import ZoneInfo
    import fcntl
    from workflows.automated_news import SharedBudget, utc, write_csv
    from workflows.agent_runner import save

    root=Path(root)
    logs=root/'outputs/logs'
    logs.mkdir(parents=True,exist_ok=True)
    with (logs/'automated_pipeline.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        budget=SharedBudget(logs/'data_bottleneck_budget.json',CAPS)
        pipe=BottleneckPipeline(root,budget,progress,targeted=targeted)
        started=perf_counter()
        status='completed'
        target={}
        try:
            if targeted:
                target=pipe.collect_targeted()
            else:
                pipe.run()
        except Exception as exc:
            status='failed'
            pipe.errors.append({'stage':'diagnostics','reason':type(exc).__name__,
                                'location':__import__('traceback').extract_tb(exc.__traceback__)[-1].name})
        day=pipe.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        root_data=root/'data/processed/data_bottleneck_resolution'/day
        outputs=pipe.outputs()
        for name,rows in outputs.items():
            save(root_data/pipe.run_id/(name+'.json'),rows)
            if not targeted:
                save(root_data/(name+'.json'),rows)
        diag=outputs['article_stage_diagnostics']
        private=len(pipe.private_frames)
        levels=Counter(str(r['generation_level']) for r in pipe.generated)
        if not pipe.generated and pipe.focus:
            levels['0']=1
        after={'run_id':pipe.run_id,'execution_mode':'live','execution_status':status,'completed_at':utc().isoformat(),
               'elapsed_seconds':round(perf_counter()-started,3),'metadata_candidates':len(diag),
               'discovered_events':len(getattr(pipe,'events',[])),'selected_events':len(pipe.selected),
               'outlets':len({r['outlet'] for r in diag}),'countries':len({r['country'] for r in diag}-{'Unknown'}),
               'identity_passed':sum(r.get('same_event_candidate',False) for r in pipe.identity.values()),
               'confirmed_independent_origins':max((r['independent_origins'] for r in pipe.track_b),default=0),
               'statements':len(pipe.track_b),'detail_records':sum(i['detail_returned'] for i in pipe.detail_info.values()),
               'body_acquired':sum(i['body_words']>0 for i in pipe.detail_info.values()),
               'track_b_evidence_articles':sum(aid in pipe.content and scope in TEXT_EVIDENCE for aid,scope in pipe.scope.items()),
               'private_local_articles':private,'displayable_framing':len(pipe.frames),'framing_count':len(pipe.frames),
               'llm_success':pipe.stats['press_llm_success'],'external_eligible':sum(r['permissions']['external_llm']=='allowed' for r in diag),
               'generation_level':max((r['generation_level'] for r in pipe.generated),default=0),
               'levels':{str(i):levels[str(i)] for i in range(4)},
               'publications':dict(Counter(r['action'] for r in outputs['publication_results'] if r['action']!='withheld'))}
        audit={'summary':after,'history':pipe.trace,'errors':pipe.errors,'scope':'Phase 12.3.1 · 비공개 본문 평가' if targeted else 'Phase 12.3.1 · Live',
               'targeted':target,'data_day':day,'retrieval_attempts':pipe.search_history,'official_requests':pipe.official.audit,
               'rss_results':pipe.news.work.get('rss_http_results',[]),'provider_errors':pipe.news.work.get('provider_errors',[]),
               'private_origin_counts':dict(getattr(pipe,'private_origin_counts',{})),
               'usage':{'requests':dict(budget.counts),'budget':CAPS,'openai_usage':budget.usage,
                        'cumulative':dict(budget.used),'provider_quota_before':pipe.news.work.get('quota_before')}}
        save(logs/'data_bottleneck_resolution_runs'/(pipe.run_id+'.json'),audit)
        save(logs/('data_bottleneck_targeted_run.json' if targeted else 'data_bottleneck_resolution_run.json'),audit)
        eval_path=root/'outputs/evaluation/data_bottleneck_resolution'/day
        if not targeted:
            write_csv(eval_path/'bottleneck_summary.csv',[after])
            write_csv(eval_path/'before_after_comparison.csv',[{'phase':'12.3','body_acquired':0,'private_local_articles':0,'displayable_framing':0},
                {'phase':'12.3.1','body_acquired':after['body_acquired'],'private_local_articles':private,'displayable_framing':after['displayable_framing']}])
            write_csv(eval_path/'content_retrieval_summary.csv',outputs['retrieval_comparison'] or [{'detail_returned':False}])
            write_csv(eval_path/'analysis_coverage.csv',[{'engine':'local_private','count':private,'candidate_denominator':len(diag)},
                {'engine':'displayable','count':len(pipe.frames),'candidate_denominator':len(diag)},
                {'engine':'external_llm','count':after['llm_success'],'candidate_denominator':len(diag)}])
            write_csv(eval_path/'exclusion_reasons.csv',[{'reason':k,'count':v} for k,v in Counter(x['first_block'] for x in diag).items()])
            write_csv(eval_path/'api_usage.csv',[{'service':k,'live_requests':n,'phase_requests':budget.used[k],'cap':CAPS[k]} for k,n in budget.counts.items()])
        return audit
