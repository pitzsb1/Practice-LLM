"""Phase 06 orchestration; no neutral generation or full-article framing."""
from pathlib import Path
from datetime import datetime,timezone
import json,time,os
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from schemas.news_article import NewsArticle
from schemas.news_event import NewsEvent
from tools.framing_evidence_collector import from_cached_article
from tools.factual_evidence_collector import FactualEvidenceCollector
from tools.rss_collector import OfficialCollector
from tools.evidence_safety import safe_save
from agents.headline_framing_analysis import analyze_local,validate_analysis
from agents.factual_evidence_analysis import extract_factual,validate_factual
from agents.evidence_readiness import readiness

class DualTrackEvidence:
    def __init__(self,root):
        self.root=Path(root);self.started=time.perf_counter()
        self.base=self.root/'data/processed/latest_news/2026-11-30/v2'
        self.out=self.base/'dual_track';self.out.mkdir(parents=True,exist_ok=True)
        self.evaluation=self.root/'outputs/evaluation/dual_track';self.evaluation.mkdir(parents=True,exist_ok=True)
        raw=self.root/'data/raw/latest_news/2026-11-30/v2'
        self.articles=[NewsArticle.model_validate(x)for x in json.loads((raw/'articles_metadata_final.json').read_text())]
        tops=json.loads((self.base/'top_events.json').read_text());self.events=[NewsEvent.model_validate(x)for x in tops]
        all_events=json.loads((self.base/'event_clusters.json').read_text())
        self.event_map={i:e['event_id']for e in all_events for i in e['article_ids']}
        self.major_ids={i for e in self.events for i in e.article_ids}
        self.config=json.loads((self.root/'configs/evidence_sources.json').read_text())
        self.factual_collector=FactualEvidenceCollector(self.root,self.out,self.config['sources'])
        self.framing=[];self.analyses=[];self.factual=[];self.extractions=[];self.validation=[]

    def completeness(self):
        return pd.DataFrame([{'article_id':a.article_id,'source':a.source_name,'country':a.source_country,'headline':bool(a.title),'date_verified':a.date_verified,
            'rss_description':bool(a.description),'available_excerpt':bool(a.available_excerpt),'major_event':a.article_id in self.major_ids,
            'external_api_permission':a.external_api_permission}for a in self.articles])

    def collect_framing(self):
        self.framing=[from_cached_article(a,self.event_map.get(a.article_id),local_metadata_authorized=True)for a in self.articles]
        self.framing_requests=[]
        checkpoint=self.out/'track_a_access_checks.json'
        if checkpoint.exists():self.framing_requests=json.loads(checkpoint.read_text())
        else:
            def check(a):
                client=OfficialCollector();record={'article_id':a.article_id,'url':a.url,'metadata_text_persisted':False,'status':'started'}
                if not client.allowed(a.url):record['status']='robots_disallowed_or_unverified'
                else:
                    try:
                        r=client.session.head(a.url,timeout=(5,12),allow_redirects=False)
                        record.update(status='head_access_only_new_text_permission_unknown',http_status=r.status_code)
                    except Exception as e:record.update(status='network_error',error_type=type(e).__name__)
                return record
            majors=[a for a in self.articles if a.article_id in self.major_ids]
            safe_save(checkpoint,[{'article_id':a.article_id,'status':'started_no_retry'}for a in majors])
            self.framing_requests=list(ThreadPoolExecutor(4).map(check,majors));safe_save(checkpoint,self.framing_requests)
        return pd.DataFrame([{'article_id':f.article_id,'source':f.source_name,'headline':bool(f.headline),'subheadline':bool(f.subheadline),
            'section_headings':len(f.section_headings),'lead_paragraph':bool(f.lead_paragraph),'rss_description':bool(f.rss_description),
            'available_excerpt':bool(f.available_excerpt),'level':f.evidence_scope,'evidence_items':len(f.evidence_items)}for f in self.framing])

    def analyze_framing(self):
        self.analyses=[analyze_local(f)for f in self.framing if f.article_id in self.major_ids]
        by_id={f.article_id:f for f in self.framing}
        self.validation=[row for a in self.analyses for row in validate_analysis(a,by_id[a.article_id])]
        return pd.DataFrame([{'article_id':a.article_id,'event_id':a.event_id,'source':a.source_name,'country':a.source_country,'level':a.evidence_scope,
            'status':a.analysis_status,'frames':a.framing_types,'action_status':a.action_status,
            'focus_quotes':[o.evidence_text for o in a.observations if o.category in('evaluative_expression','responsibility_expression','core_action')]}for a in self.analyses])

    def source_review(self):
        self.access=self.factual_collector.access_review()
        by_id={r['source_id']:r for r in self.access}
        for source in self.config['sources']:source['accessibility_review']=by_id.get(source['source_id'])
        safe_save(self.root/'configs/evidence_sources.json',self.config)
        return pd.DataFrame(self.access)

    def queries(self):
        self.search_queries=self.factual_collector.queries(self.events,self.articles)
        return pd.DataFrame(self.search_queries)

    def collect_factual(self):
        self.factual,self.factual_status=self.factual_collector.collect(self.search_queries)
        return pd.DataFrame([{'evidence_id':e.evidence_id,'source':e.source_name,'type':e.source_type,'title':e.document_title,'url':e.document_url,
            'scope':e.evidence_scope,'content_available':bool(e.evidence_text),'relevance':e.relevance_status}for e in self.factual])

    def analyze_factual(self):
        self.extractions=[extract_factual(e.event_id,self.factual)for e in self.events]
        self.factual_validation=[v for x in self.extractions for v in validate_factual(x,self.factual)]
        return pd.DataFrame([{'event_id':e.event_id,'status':e.status,'fact_candidates':len(e.fact_candidates),'attributed_claims':len(e.attributed_claims),'content_ids':len(e.evidence_ids)}for e in self.extractions])

    def readiness(self):
        return pd.DataFrame([readiness(e.event_id,self.framing,self.analyses,self.factual,next(x for x in self.extractions if x.event_id==e.event_id))for e in self.events])

    def save(self):
        frame=self.collect_framing()
        for filename,value in [('framing_evidence.json',[f.model_dump()for f in self.framing]),('framing_analyses.json',[a.model_dump()for a in self.analyses]),
            ('factual_evidence.json',[e.model_dump()for e in self.factual]),('fact_candidates.json',[s.model_dump()for e in self.extractions for s in e.fact_candidates]),
            ('attributed_claims.json',[s.model_dump()for e in self.extractions for s in e.attributed_claims]),('factual_extractions.json',[e.model_dump()for e in self.extractions])]:safe_save(self.out/filename,value)
        frame.to_csv(self.out/'framing_evidence_summary.csv',index=False)
        pd.DataFrame([e.model_dump(exclude={'evidence_text'})for e in self.factual]).to_csv(self.out/'factual_evidence_summary.csv',index=False)
        pd.DataFrame(self.validation).to_csv(self.out/'evidence_validation.csv',index=False)
        self.readiness().to_csv(self.out/'event_analysis_readiness.csv',index=False)
        summary=pd.DataFrame([{'article_id':a.article_id,'event_id':a.event_id,'source':a.source_name,'country':a.source_country,'scope':a.evidence_scope,
            'framing_types':a.framing_types,'action_status':a.action_status,'method':a.method,
            'focus_quotes':[o.evidence_text for o in a.observations if o.category in('framing_type','evaluative_expression','responsibility_expression')],
            'evidence_ids':list(dict.fromkeys(o.evidence_id for o in a.observations))}for a in self.analyses])
        summary.to_csv(self.evaluation/'framing_comparison.csv',index=False)
        self.readiness().to_csv(self.evaluation/'event_evidence_comparison.csv',index=False)
        ledger_path=self.factual_collector.budget.path;ledger=json.loads(ledger_path.read_text())if ledger_path.exists()else[]
        counts={k:sum(r['kind']==k for r in ledger)for k in self.factual_collector.budget.LIMITS}
        metrics={'article_count':len(self.framing),'headline_count':sum(bool(f.headline)for f in self.framing),'subheadline_count':sum(bool(f.subheadline)for f in self.framing),
            'section_heading_article_count':sum(bool(f.section_headings)for f in self.framing),'lead_paragraph_count':sum(bool(f.lead_paragraph)for f in self.framing),
            'rss_description_count':sum(bool(f.rss_description)for f in self.framing),'available_excerpt_count':sum(bool(f.available_excerpt)for f in self.framing),
            'level_counts':frame.level.value_counts().to_dict(),'framing_analyses':len(self.analyses),'grounding_location_rate':sum(v['quote_located']for v in self.validation)/max(1,len(self.validation)),
            'detector_unsupported_observations':sum(not v['detector_supported']for v in self.validation),'scope_violations':sum(not v['scope_valid']for v in self.validation),
            'semantic_accuracy':None,'factual_metadata_documents':len(self.factual),'related_content_documents':sum(e.relevance_status=='event_related_content_confirmed'for e in self.factual),
            'usable_factual_content':sum(bool(e.evidence_text)for e in self.factual),'fact_candidates':sum(len(e.fact_candidates)for e in self.extractions),
            'track_b_grounding_location_rate':sum(v['quote_located']for v in self.factual_validation)/len(self.factual_validation)if self.factual_validation else None,
            'attributed_claims':sum(len(e.attributed_claims)for e in self.extractions),'api_counts':counts,'reported_credits':sum(((r.get('metadata')or{}).get('usage')or{}).get('credits',0)for r in ledger),
            'api_elapsed_seconds':sum((r.get('metadata')or{}).get('elapsed_seconds',0)for r in ledger),'elapsed_seconds':round(time.perf_counter()-self.started,3),
            'factual_status':self.factual_status,'readiness':self.readiness().to_dict(orient='records'),
            'limitations':['Evidence quote location is not semantic entailment or accuracy.','All framing analysis is local lexical interpretation, limited to supplied scope.',
                'Project input authorization is not a publisher licence. New unknown-permission text was not collected or transmitted.',
                'Track B metadata is not factual grounding; no neutral generation or cross-verification performed.']}
        safe_save(self.evaluation/'metrics.json',metrics);safe_save(self.root/'outputs/logs/dual_track_evidence_2026-11-30.json',metrics)
        return metrics

    def plots(self):
        os.environ.setdefault('MPLCONFIGDIR',str(self.root/'.venv/matplotlib'))
        import matplotlib;matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        paths=[]
        def bar(values,title,name):
            fig,ax=plt.subplots(figsize=(11,5));values.plot.bar(ax=ax);ax.set_title(title);ax.set_ylabel('Count');fig.tight_layout()
            if isinstance(values,pd.DataFrame)and len(values.columns)>1:
                ax.legend(loc='upper left',bbox_to_anchor=(1.01,1),fontsize=8)
                fig.tight_layout()
            p=self.evaluation/(name+'.png');fig.savefig(p,dpi=140);plt.close(fig);paths.append(str(p))
        frame=pd.DataFrame([{'source':f.source_name,'level':f.evidence_scope,'headline':bool(f.headline),'subheadline':bool(f.subheadline),
            'section_headings':bool(f.section_headings),'lead':bool(f.lead_paragraph),'rss_description':bool(f.rss_description),'excerpt':bool(f.available_excerpt)}for f in self.framing])
        bar(frame[['headline','subheadline','section_headings','lead','rss_description','excerpt']].sum(),'Actually available framing text types','text_types')
        bar(pd.crosstab(frame.source,frame.level),'Framing levels by publisher (local scoped processing)','publisher_levels')
        bar(frame.level.value_counts().reindex(['A1','A2','A3'],fill_value=0),'A1/A2/A3 evidence levels','evidence_levels')
        frames=pd.DataFrame([{'source':a.source_name,'frame':t}for a in self.analyses for t in a.framing_types])
        bar(pd.crosstab(frames.source,frames.frame),'Local lexical framing tags (not publisher bias)','framing_types')
        focus=pd.DataFrame([{'event_publisher':a.event_id[-6:]+' / '+a.source_name,'emphasis':o.interpretation}for a in self.analyses for o in a.observations if o.category=='framing_type'])
        bar(pd.crosstab(focus.event_publisher,focus.emphasis),'Event/publisher framing emphasis (local lexical tags)','event_focus_observation_counts')
        if self.factual:bar(pd.Series([e.source_type for e in self.factual]).value_counts(),'Track B metadata candidates only (not content evidence)','track_b_sources')
        else:bar(pd.Series({'No retrieved metadata':0}),'Track B: no retrieved evidence','track_b_sources')
        ready=self.readiness().set_index('event_id')
        bar(ready[['framing_source_count','usable_content_evidence_count']],'Framing publishers vs usable factual content','event_evidence')
        fields=['headline_analysis_ready','supplementary_framing_ready','full_article_analysis_ready','multi_source_framing_ready','factual_evidence_ready','cross_verification_ready','neutral_brief_ready','detailed_neutral_summary_ready']
        fig,ax=plt.subplots(figsize=(12,4));ax.imshow(ready[fields].astype(int).values,vmin=0,vmax=1,cmap='Blues',aspect='auto');ax.set_xticks(range(len(fields)),fields,rotation=40,ha='right');ax.set_yticks(range(len(ready)),[e[-6:]for e in ready.index]);ax.set_title('Readiness only: 1 yes / 0 no (not completed verification)')
        fig.tight_layout();p=self.evaluation/'readiness_heatmap.png';fig.savefig(p,dpi=140);plt.close(fig);paths.append(str(p));return paths
