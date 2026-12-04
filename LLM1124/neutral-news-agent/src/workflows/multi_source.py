"""Phase 12.3 comparison branch of the existing live LangGraph."""
from collections import Counter
import hashlib
from datetime import date, timedelta
import json
from urllib.parse import urlsplit

from agents.content_framing_analysis import analyze_openai
from agents.neutral_synthesis import render_card, synthesize
from agents.event_expansion import expanded_elements, identity_check
from agents.statement_verification import classify, evaluate, hydrate, make_clusters, normalize_inputs
from dotenv import dotenv_values
from openai import OpenAI
from schemas.cross_verification import EvidenceRelation
from schemas.news_article import NewsArticle
from tools.content_independence import wire_origin
from tools.newsapi_ai_client import NewsApiAiClient
from workflows.automated_news import Pipeline, update_feed, utc
from workflows.korean_briefing import fingerprint, hangul

MULTI_DATASETS=('selected_events','retrieved_articles','event_identity_results','content_validation',
                'source_origin_groups','article_framing_analyses','media_comparison',
                'normalized_statements','statement_evidence_mapping','verification_results',
                'generated_briefings','publication_results')


def domain(url):
    return (urlsplit(url).hostname or '').removeprefix('www.')


def press_policy(row, policies):
    return next((p for p in policies.values() if p['source_type']=='press'
                 and p['official_domain'].removeprefix('www.')==domain(row['canonical_url'])),{})


def article_permissions(row, policies):
    policy=press_policy(row,policies)
    direct=row['collection_method']!='newsapi_ai'
    local=direct and policy.get('local_processing_allowed')=='allowed'
    return {'local':local,'external':local and policy.get('external_llm_processing_allowed')=='allowed',
            'derived':local and policy.get('derived_output_allowed')=='allowed'
               and policy.get('local_display_allowed')=='allowed',
            'link':direct and policy.get('local_display_allowed')=='allowed'}


def origin_for(article, text='', authors=()):
    origin,basis=wire_origin(authors,text,article.get('canonical_url',''))
    if origin:
        return {'origin_id':'wire:'+origin,'origin_identity_confirmed':True,
                'independent_origin_confirmed':False,'basis':basis}
    return {'origin_id':'unknown:'+article['article_id'],'origin_identity_confirmed':False,
            'independent_origin_confirmed':False,'basis':'article_provenance_unconfirmed'}


def origin_for_statement(article, span, authors=()):
    from agents.statement_verification import explicit_attribution
    attribution=explicit_attribution(span)
    if attribution['subject']:
        return {'origin_id':'speaker:'+attribution['subject'].casefold(),
                'origin_identity_confirmed':True,'independent_origin_confirmed':False,
                'basis':'explicit_repeated_statement_attribution'}
    return origin_for(article,span,authors)


def reviewed_observation(row, span, proof):
    """Verify a scope-specific provenance review against the exact evidence span."""
    if not proof or proof.get('review_status')!='confirmed' or proof.get('basis') not in (
            'original_field_reporting','independent_interview','independent_document_review'):
        return None
    if proof.get('source_url')!=row['canonical_url'] or not proof.get('origin_id'):
        return None
    if proof.get('span_sha256')!=hashlib.sha256(span.encode()).hexdigest():
        return None
    if proof.get('origin_id','').startswith(('wire:','speaker:','unknown:')):
        return None
    return {'origin_id':proof['origin_id'],'origin_identity_confirmed':True,
            'independent_origin_confirmed':True,'basis':proof['basis']}


def analysis_priority(event, by_id, policies):
    rows=[by_id[k] for k in event.get('article_ids',[]) if k in by_id]
    outlets={row['source_name'] for row in rows}
    countries={row['source_country'] for row in rows}-{None,'','Unknown'}
    possible=sum(article_permissions(row,policies)['external'] for row in rows)
    return (possible,len(countries),len(outlets),len(rows))


def can_publish_level2(identity_confirmed, verifications, validation, display_allowed):
    return bool(identity_confirmed and validation and display_allowed and any(
        row['verification_status']=='CORROBORATED' and row['confirmed_independent_origin_count']>=2
        for row in verifications))


class MultiSourcePipeline(Pipeline):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.multi={name:[] for name in MULTI_DATASETS}
        self.search_history=[]
        self.queries=set()
        self.audit_articles={}
        self.identity={}
        self.content={}
        self.frames={}
        self.statements=[]
        self.relations=[]
        self.verdicts=[]
        self.focus=None
        proof_path=self.root/'configs/verified_source_provenance.json'
        self.proofs=json.loads(proof_path.read_text()) if proof_path.exists() else {}
        self.news.work['retain_permitted_rss']=True

    def ranking(self):
        by_id={row['article_id']:row for row in self.rows}
        candidates=[ev for ev in self.events if ev['kind']=='media_cluster']
        candidates.sort(key=lambda ev:analysis_priority(ev,by_id,self.policies),reverse=True)
        self.selected=candidates[:3]
        self.focus=self.selected[0] if self.selected else None
        ranks={row['event_id']:row['ranking_score'] for row in self.clusters}
        self.multi['selected_events']=[self.event_meta(ev)|{
            'general_ranking_score':ranks.get(ev['event_id']),
            'analysis_priority':list(analysis_priority(ev,by_id,self.policies)),
            'in_depth':ev is self.focus} for ev in self.selected]
        self.datasets['selected_events']=self.multi['selected_events']
        return len(self.selected)

    def retrieval(self):
        if not self.focus:
            return 0
        self.search_press(0,'event_anchors')
        self.match_candidates()
        return len(self.audit_articles)

    def search_press(self, round_no, reason):
        if not self.focus:
            return
        ev=self.focus
        facets=expanded_elements(ev['title'])
        actors=sorted(facets['actors'])
        places=sorted(facets['places'])
        options=[actors[:2] or places[:1], (actors[:1]+places[:1]), places[:1]+actors[-1:]]
        names=list(dict.fromkeys(options[round_no]))
        day=date.fromisoformat(ev['event_date'])
        signature=tuple(sorted(names))
        if not names or signature in self.queries:
            self.search_history.append({'round':round_no,'reason':reason,'status':'no_novel_query','returned':0})
            return
        self.queries.add(signature)
        params=NewsApiAiClient.articles_params((day-timedelta(days=2)).isoformat(),
            min(day+timedelta(days=2),self.now.date()).isoformat(),count=20,keywords=names)
        params.update(articlesArticleBodyLen=0,keywordOper='and',keywordLoc='title')
        if round_no and self.audit_articles:
            present={row['source_domain'] for row in self.audit_articles.values()}
            params['ignoreSourceUri']=sorted(present)
        before=self.budget.counts['newsapi_ai']
        data=self.news.provider('articles',params) if self.news.work.get('policy') and self.budget.used['newsapi_ai']<self.budget.caps['newsapi_ai'] else {}
        extra=self.news.ingest(data,include_bodies=False) if data else []
        by_url={row['canonical_url']:row for row in self.rows}
        for article in extra:
            by_url.setdefault(article.canonical_url,article.model_dump(mode='json'))
        self.rows=list(by_url.values())
        called=self.budget.counts['newsapi_ai']>before
        self.search_history.append({'round':round_no,'reason':reason,'status':'retrieved' if data else
            'provider_request_failed' if called else 'quota_or_permission_unavailable','returned':len(extra)})

    def match_candidates(self):
        ev=self.focus
        if not ev:
            return
        rows=[NewsArticle.model_validate(a) for a in self.rows]
        seeds=[a for a in rows if a.article_id in ev['article_ids']]
        if not seeds:
            return
        representative=next((a for a in seeds if a.title==ev['title']),seeds[0])
        rows=[a for a in rows if a.published_at and abs((a.published_at-representative.published_at).total_seconds())<=72*3600]
        enc=self.news.model().encode([representative.title,*[a.title for a in rows]],normalize_embeddings=True)
        self.audit_articles={}
        self.identity={}
        self.stats['identity_examined']=len(rows)
        for index,a in enumerate(rows,1):
            result=identity_check(representative,a,float(enc[0]@enc[index]),window_hours=72)
            if a.article_id==representative.article_id:
                result['identity_status']='discovery_seed'
            self.identity[a.article_id]=result|{'article_id':a.article_id}
            if a.article_id!=representative.article_id and not result['same_event_candidate']:
                continue
            row=a.model_dump(mode='json')
            policy=article_permissions(row,self.policies)
            self.audit_articles[a.article_id]={'article_id':a.article_id,'event_id':ev['event_id'],
                'outlet':a.source_name,'country':a.source_country,'published_at':row['published_at'],
                'source_domain':domain(a.canonical_url),'collection_method':a.collection_method,
                'scope':'제목과 발행 메타데이터',
                'url':a.canonical_url if policy['link'] else None}
        self.multi['retrieved_articles']=list(self.audit_articles.values())
        self.multi['event_identity_results']=list(self.identity.values())

    def official_retrieval(self):
        if self.focus:
            self.find_official(self.focus,0)
        return len(self.datasets['retrieved_sources'])

    def content_validation(self):
        for row in self.rows:
            aid=row['article_id']
            if aid not in self.audit_articles:
                continue
            permissions=article_permissions(row,self.policies)
            # RSS excerpts require a scoped publisher permission. The collector's
            # metadata-only records intentionally omit restricted source text.
            text=(row.get('available_excerpt') or row.get('description')) if permissions['local'] else None
            if text:
                self.content[aid]=(row,text,permissions)
            self.multi['content_validation']=[
                r for r in self.multi['content_validation'] if r['article_id']!=aid]
            self.multi['content_validation'].append({'article_id':aid,'scope':'RSS 설명' if text else '제목과 발행 메타데이터',
                'permission':permissions,'body_obtained':False,'analysis_eligible':bool(text),
                'reason':'scope_verified' if text else 'local_permission_unknown' if not permissions['local'] else 'permitted_text_not_available'})
        return len(self.content)

    def analysis(self):
        key=dotenv_values(self.root/'.env').get('OPENAI_API_KEY')
        for aid,(row,text,perm) in self.content.items():
            if aid in self.frames or not perm['derived']:
                continue
            meta={'article_id':aid,'media_name':row['source_name'],'source_country':row['source_country'],
                  'url':row['canonical_url'],'title':row['title'],'published_at':row['published_at']}
            scope={'temporary_processing_permission':'allowed','external_api_permission':'allowed' if perm['external'] else 'unknown'}
            try:
                if key and perm['external'] and self.budget.used['openai']<self.budget.caps['openai']:
                    result, usage=analyze_openai(meta,text,
                        {'event_id':self.focus['event_id']},scope,OpenAI(api_key=key,max_retries=0,timeout=40),
                        lambda:self.budget.reserve('openai'),language='ko')
                    if usage:
                        self.budget.usage.append(usage)
                    self.stats['press_llm_success']+=1
                else:
                    from agents.content_framing_analysis import analyze_local
                    result=analyze_local(meta,text,self.focus|{'representative_title':self.focus['title']},scope,self.now.isoformat())
                self.frames[aid]=result
            except Exception as exc:
                self.errors.append({'stage':'press_analysis','reason':type(exc).__name__})
        self.multi['article_framing_analyses']=[{'article_id':aid,'scope':'RSS 설명',
            'engine':obj.analysis_engine,'framing_types':obj.framing_types,'frame_signal_counts':obj.frame_signal_counts,
            'main_actors':obj.main_actors,
            'overview':obj.core_event if obj.core_event and hangul(obj.core_event) else None,
            'emphasis':[value for value in obj.emphasis if hangul(value)],
            'attributions':obj.quotation_subjects,'statements':len(obj.statements)}
            for aid,obj in self.frames.items()]
        return len(self.frames)

    def framing(self):
        self.multi['media_comparison']=[self.audit_articles[row['article_id']]|row for row in self.multi['article_framing_analyses']]
        return len(self.multi['media_comparison'])

    def verification(self):
        from agents.content_framing_analysis import sentences
        self.multi['source_origin_groups']=[{'article_id':row['article_id'],**origin_for(original,
            self.content[row['article_id']][1] if row['article_id'] in self.content else '')}
            for row in self.audit_articles.values()
            for original in self.rows if original['article_id']==row['article_id']]
        self.statements=[]
        self.relations=[]
        self.verdicts=[]
        for aid,obj in self.frames.items():
            _,text,_=self.content[aid]
            spans=sentences(text)
            rendering={item.statement_id:item.statement for item in obj.statements}
            for claim in normalize_inputs([s.model_dump() for s in obj.statements
                                          if s.proposition_key.count('|')>=2]):
                index=claim.original_locator['sentence_index']
                if not 0<=index<len(spans):
                    continue
                hydrate(claim,spans[index][2],'rss_description')
                claim.evidence_scope='rss_description'
                self.statements.append(claim)
                links=[]
                for other,(source,content,_) in self.content.items():
                    other_spans=sentences(content)
                    for i,(start,end,span) in enumerate(other_spans):
                        relation,reason,checks=evaluate(claim,span,[v[2] for v in other_spans[max(0,i-1):i+2]])
                        if relation=='unrelated':
                            continue
                        origin=origin_for_statement(source,span)
                        proof_id=hashlib.sha256((source['canonical_url']+'\n'+span).encode()).hexdigest()
                        if not origin['origin_identity_confirmed']:
                            origin=reviewed_observation(source,span,self.proofs.get(proof_id)) or origin
                        links.append(EvidenceRelation(statement_id=claim.statement_id,article_id=other,
                            evidence_id=f'{other}:rss:{i}',source_url=source['canonical_url'],
                            origin_id=origin['origin_id'],origin_identity_confirmed=origin['origin_identity_confirmed'],
                            independent_origin_confirmed=origin['independent_origin_confirmed'],relation=relation,semantic_support_status='limited_tuple_rule',
                            retrieval_similarity=0,tfidf_similarity=0,checks=checks,sentence_index=i,start_char=start,end_char=end,
                            context_sentence_indices=[i],source_metadata_verified=True,context_reviewed=True,
                            reason=reason,evidence_scope='rss_description'))
                self.relations.extend(links)
                rendered=rendering.get(claim.parent_statement_id,'')
                self.verdicts.append(classify(claim,links).model_dump()|{
                    'korean_text':rendered if hangul(rendered) else None})
        self.multi['normalized_statements']=[s.model_dump() for s in self.statements]
        self.multi['statement_evidence_mapping']=[r.model_dump() for r in self.relations]
        self.multi['verification_results']=self.verdicts
        self.statement_groups=make_clusters(self.statements)
        return len(self.verdicts)

    def evidence_decision(self):
        self.decision='additional' if self.focus else 'synthesis'
        return len(self.verdicts)

    def additional(self):
        if not self.focus:
            return 0
        for round_no in (1,2):
            outlets={x['outlet'] for x in self.audit_articles.values()}
            countries={x['country'] for x in self.audit_articles.values()}-{'Unknown'}
            reason='outlet_diversity' if len(outlets)<3 else 'country_diversity' if len(countries)<2 else 'confirmed_origin_or_claim_evidence'
            self.search_press(round_no,reason)
        self.match_candidates()
        if self.focus:
            self.find_official(self.focus,1)
            self.find_official(self.focus,2)
        self.content_validation()
        self.analysis()
        self.framing()
        return self.verification()

    def synthesis(self):
        if not self.focus:
            return 0
        by_id={row['statement_id']:row for row in self.verdicts}
        cards={}
        refs={}
        for statement in self.statements:
            sid=statement.statement_id
            verification=by_id[sid]
            if verification['verification_status']!='CORROBORATED':
                continue
            relations=[item for item in self.relations if item.statement_id==sid and
                       item.relation=='supports' and item.independent_origin_confirmed]
            approved={}
            for relation in relations:
                metadata,_,permissions=self.content[relation.article_id]
                if not permissions['external'] or not permissions['derived']:
                    continue
                approved.setdefault(relation.origin_id,relation)
            if len(approved)<2:
                continue
            support=[item.model_dump() for item in approved.values()]
            card=render_card({'statement':statement.model_dump(),'verification':verification,
                              'member_ids':[sid],'refs':support})
            if not card:
                continue
            cards[sid]=card
            for item in approved.values():
                source,_,_=self.content[item.article_id]
                policy=press_policy(source,self.policies)
                refs[item.source_url]={'name':policy['source_name'],'source_id':policy['source_id'],
                    'country':policy['country'],'date':source['published_at'][:10],'url':item.source_url,
                    'kind':'press','scope':'RSS 설명','origin':item.origin_id,'supports_brief':True}
        if cards and can_publish_level2(True,self.verdicts,True,bool(refs)):
            news,validation=synthesize({'event_id':self.focus['event_id'],'event_title':'교차검증 기사'},
                cards,display_permission='allowed')
            if validation['rule_validation_passed'] and news.generation_level==2:
                used={url for citation in news.citations for url in citation.source_urls}
                citations=[ref for url,ref in refs.items() if url in used]
                independent_origins={origin for citation in news.citations for origin in citation.source_origin}
                raw=news.model_dump(mode='json')|{
                    'run_id':self.run_id,'event_date':self.focus['event_date'],'updated_at':utc().isoformat(),
                    'discovered_at':self.now.isoformat(),'execution_mode':'live','publication_status':'validated_local',
                    'verification_status':'CORROBORATED','confirmed_independent_origin_count':len(independent_origins),
                    'validation':validation,'sources':citations,'local_display_policy':'multi_source',
                    'article_count':len(citations),'media_count':len({r['name'] for r in citations}),
                    'country_count':len({r['country'] for r in citations}),'region':'Middle East',
                    'media_comparison':self.multi['media_comparison']}
                self.generated.append(raw)
                self.localize_generated()
                path=self.root/'data/processed/automated_pipeline/korean_presentations.json'
                versions=json.loads(path.read_text()) if path.exists() else {}
                if versions.get(raw['event_id'],{}).get('fingerprint')==fingerprint(raw):
                    self.multi['generated_briefings']=self.generated.copy()
                    return 1
                self.generated.clear()
        self.errors.append({'stage':'synthesis','event_id':self.focus['event_id'],
            'reason':'no_independently_supported_publishable_claim' if self.content else 'no_verified_licensed_article_text'})
        return 0

    def publication(self):
        if self.generated:
            self.multi['publication_results']=update_feed(
                self.root/'data/processed/automated_pipeline/feed.json',self.generated)
            return len(self.multi['publication_results'])
        self.multi['publication_results']=[{'event_id':self.focus['event_id'],'run_id':self.run_id,
            'action':'withheld','generation_level':0,'reason':self.errors[-1]['reason']}] if self.focus else []
        return 0


CAPS={'newsapi_ai':15,'gnews':2,'openai':12,'tavily':0}


def run_multi_source(root, progress=None):
    import fcntl
    from pathlib import Path
    from time import perf_counter
    from zoneinfo import ZoneInfo
    from workflows.agent_runner import save
    from workflows.automated_news import SharedBudget, utc, write_csv

    root=Path(root)
    logs=root/'outputs/logs'
    logs.mkdir(parents=True,exist_ok=True)
    with (logs/'automated_pipeline.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        budget=SharedBudget(logs/'multi_source_verification_budget.json',CAPS)
        pipe=MultiSourcePipeline(root,budget,progress)
        begin=perf_counter()
        status='completed'
        try:
            pipe.run()
        except Exception as exc:
            status='failed'
            pipe.errors.append({'stage':'pipeline','reason':type(exc).__name__})
        day=pipe.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        base=root/'data/processed/multi_source_verification'/day
        articles=list(pipe.audit_articles.values())
        by_country=Counter(row['country'] for row in articles)
        by_outlet=Counter(row['outlet'] for row in articles)
        states=Counter(row['verification_status'] for row in pipe.verdicts)
        levels=Counter(str(row['generation_level']) for row in pipe.generated)
        levels['0']=int(pipe.focus is not None and not pipe.generated)
        publications=Counter(row['action'] for row in pipe.multi['publication_results'])
        stats={'run_id':pipe.run_id,'execution_mode':'live','execution_status':status,
               'completed_at':utc().isoformat(),'elapsed_seconds':round(perf_counter()-begin,3),
               'collected_articles':len(getattr(pipe,'rows',[])),
               'discovered_events':len(getattr(pipe,'events',[])),
               'selected_events':len(pipe.selected),'focused_events':int(pipe.focus is not None),
               'metadata_candidates':len(articles),'identity_examined':pipe.stats['identity_examined'],
               'identity_passed':sum(r['same_event_candidate'] and r['identity_status']!='discovery_seed'
                                     for r in pipe.identity.values()),
               'analysis_eligible':len(pipe.content),'outlets':len(by_outlet),'countries':len(by_country.keys()-{'Unknown'}),
               'official_matches':len(pipe.datasets['retrieved_sources']),
               'confirmed_independent_origins':len({rel.origin_id for rel in pipe.relations if
                   rel.relation=='supports' and rel.independent_origin_confirmed}),
               'llm_success':pipe.stats['press_llm_success'],'framing_count':len(pipe.frames),
               'statements':len(pipe.statements),'unique_statements':len(getattr(pipe,'statement_groups',[])),
               'verification_counts':dict(states),
               'generation_level':max((row['generation_level'] for row in pipe.generated),default=0),
               'publications':{k:v for k,v in publications.items() if k!='withheld'},
               'levels':{str(i):levels[str(i)] for i in range(4)}}
        for name,rows in pipe.multi.items():
            save(base/(name+'.json'),rows)
            save(base/pipe.run_id/(name+'.json'),rows)
        audit={'summary':stats,'history':pipe.trace,'errors':pipe.errors,
               'retrieval_attempts':pipe.search_history,'official_requests':pipe.official.audit,
               'rss_results':pipe.news.work.get('rss_http_results',[]),
               'provider_errors':pipe.news.work.get('provider_errors',[]),
               'usage':{'requests':budget.counts,'budget':CAPS,'openai_usage':budget.usage,
                        'provider_quota_before':pipe.news.work.get('quota_before'),
                        'estimated_cost_usd':sum((x.get('input_tokens',0)*.75+x.get('output_tokens',0)*4.5)/1e6 for x in budget.usage)},
               'scope':'Phase 12.3 · Live','data_day':day}
        save(logs/'multi_source_verification_runs'/(pipe.run_id+'.json'),audit)
        save(logs/'multi_source_verification_run.json',audit)
        evaluation=root/'outputs/evaluation/multi_source_verification'/day
        write_csv(evaluation/'retrieval_summary.csv',[{'collected':stats['collected_articles'],
            'candidates':len(articles),'metadata_identity_passed':stats['identity_passed'],'analysis_eligible':len(pipe.content)}])
        write_csv(evaluation/'media_coverage.csv',[{'outlet':o,'country':c,'articles':n}
            for (o,c),n in Counter((r['outlet'],r['country']) for r in articles).items()])
        write_csv(evaluation/'framing_comparison.csv',pipe.multi['article_framing_analyses'] or
                  [{'scope':'no_licensed_text','analysis_count':0}])
        write_csv(evaluation/'source_independence.csv',pipe.multi['source_origin_groups'])
        write_csv(evaluation/'verification_summary.csv',[{'status':kind,'count':states[kind]} for kind in
            ('CORROBORATED','SINGLE_SOURCE_SUPPORTED','ATTRIBUTED_CLAIM','CONFLICTING','INSUFFICIENT_EVIDENCE','UNSUPPORTED')])
        write_csv(evaluation/'generation_summary.csv',[{'level':k,'count':v} for k,v in stats['levels'].items()])
        write_csv(evaluation/'api_usage.csv',[{'service':name,'requests':count,'limit':CAPS[name]} for name,count in budget.counts.items()])
        return audit
