"""Notebook-facing orchestration and reproducible event-discovery artifacts."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import time
import numpy as np
import pandas as pd
from schemas.news_article import NewsArticle
from tools.latest_news_collector import deduplicate
from tools.tavily_search import safe_save
from agents.event_clustering import normalize_title, elements, similarity_matrices, cluster_labels, make_events, threshold_comparison, review_pairs
from agents.event_ranking import rank_events, select_top_events


class EventDiscovery:
    def __init__(self, root, day):
        self.root=Path(root);self.day=day;self.started=time.perf_counter()
        self.raw=self.root/'data/raw/latest_news'/day
        self.out=self.root/'data/processed/latest_news'/day;self.out.mkdir(parents=True,exist_ok=True)
        self.eval=self.root/'outputs/evaluation/event_discovery'/day;self.eval.mkdir(parents=True,exist_ok=True)
        self.as_of=datetime.fromisoformat(json.loads((self.raw/'run_context.json').read_text())['as_of'])
        candidates=[NewsArticle.model_validate(x)for x in json.loads((self.raw/'articles_metadata.json').read_text())]
        self.articles=deduplicate([a for a in candidates if a.date_verified and a.published_at and a.published_at<=self.as_of and a.relevance_status.startswith('matched')])
        self.quarantined=[a.article_id for a in candidates if a.article_id not in {a.article_id for a in self.articles}]
        self.events=[];self.threshold=None;self.selection_rationale=None

    def preprocess(self):
        return pd.DataFrame([{'article_id':a.article_id,'source_name':a.source_name,'country':a.source_country,'title':a.title,
            'normalized_title':normalize_title(a.title),'published_at':a.published_at.isoformat(),'url':a.url,
            'event_elements':{k:sorted(v)for k,v in elements(a.title).items()},'wire_service':a.wire_service,'evidence_scope':a.evidence_scope}for a in self.articles])

    def embed(self):
        os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
        self.baseline,self.semantic,self.improved,self.guards,self.vectors,self.embedding_seconds=similarity_matrices(self.articles,self.root/'.venv/models/all-MiniLM-L6-v2')
        return {'model':'sentence-transformers/all-MiniLM-L6-v2','shape':list(self.vectors.shape),'local_only':True,'embedding_api_requests':0,'embedding_seconds':self.embedding_seconds}

    def compare(self):
        self.comparison=threshold_comparison(self.articles,self.baseline,self.improved)
        self.samples=review_pairs(self.articles,self.baseline,self.semantic,self.guards)
        return self.comparison

    def cluster(self, threshold, rationale):
        self.threshold=threshold;self.selection_rationale=rationale
        self.labels=cluster_labels(self.improved,threshold)
        self.events=make_events(self.articles,self.labels,self.improved,'local_minilm_event_guard_complete_linkage')
        return self.members()

    def members(self):
        by_id={a.article_id:a for a in self.articles}
        return pd.DataFrame([{'event_id':e.event_id,'representative_title':e.representative_title,'country_count':e.country_count,
            'source_count':e.source_count,'tier':e.tier,'article_title':by_id[i].title,'source':by_id[i].source_name,
            'country':by_id[i].source_country,'published_at':by_id[i].published_at.isoformat(),'url':by_id[i].url}
            for e in self.events for i in e.article_ids])

    def rank(self):
        self.rankings=rank_events(self.events,self.articles,self.as_of)
        self.top=select_top_events(self.rankings)
        return self.rankings

    def save(self):
        safe_save(self.out/'articles_cleaned.json',[a.model_dump(mode='json')for a in self.articles])
        safe_save(self.out/'event_clusters.json',[e.model_dump()for e in self.events])
        pd.DataFrame([e.model_dump()for e in self.events]).to_csv(self.out/'event_clusters.csv',index=False)
        self.rankings.to_csv(self.out/'event_rankings.csv',index=False)
        safe_save(self.out/'top_events.json',self.top)
        self.samples.to_csv(self.out/'clustering_review_samples.csv',index=False)
        self.members().to_csv(self.out/'event_cluster_members.csv',index=False)
        self.comparison.to_csv(self.eval/'threshold_comparison.csv',index=False)
        self.comparison.groupby('method',as_index=False).agg(thresholds_tested=('threshold','count'),max_cross_country_candidates=('cross_country_clusters','max')).to_csv(self.eval/'baseline_vs_improved.csv',index=False)
        np.save(self.eval/'semantic_similarity.npy',self.semantic)
        np.save(self.eval/'title_embeddings.npy',self.vectors)
        provenance=json.loads((self.root/'.venv/models/model_provenance.json').read_text())
        log={'run_date':self.day,'as_of':self.as_of.isoformat(),'input_articles':len(self.articles),'quarantined_unverified_date_articles':self.quarantined,
             'cluster_count':len(self.events),'multi_article_clusters':sum(e.article_count>1 for e in self.events),
             'cross_country_clusters':sum(e.country_count>=2 for e in self.events),'tier_a_count':sum(e.tier=='A'for e in self.events),
             'top_events':len(self.top),'analysis_ready_events':sum(e.analysis_ready for e in self.events),
             'threshold':self.threshold,'threshold_selection_rationale':self.selection_rationale,'embedding_model':provenance,
             'embedding_seconds':self.embedding_seconds,'elapsed_seconds':round(time.perf_counter()-self.started,3),
             'ranking_weights':{'source_diversity':.30,'country_diversity':.25,'recency':.25,'coherence':.20},
             'ranking_normalization':'source diversity: distinct metadata origin units / observed max; known same-wire origins counted once; countries / observed max; recency exp(-age_days/7); coherence mean pair similarity, singleton=0',
             'independence':'Unknown remains null and earns no independent-evidence bonus. Publisher country diversity is not factual corroboration.',
             'event_date_basis':'earliest publication date, not verified occurrence date','external_embedding_api_requests':0,'openai_requests':0,
             'accuracy_precision_recall':None,'gold_labels':'not_human_validated; blank review labels retained',
             'limitations':['Headline-based same-event candidates require human review. No article framing, facts, cross-verification or synthesis performed.',
                 'Complete-linkage guards reduce chaining but can over-split follow-up reports; thresholds are provisional.',
                 'Analysis-ready requires content evidence and permissions, not ranking score. All events remain analysis_ready=false.']}
        safe_save(self.root/'outputs/logs'/f'event_discovery_{self.day}.json',log)
        return log

    def plot(self):
        os.environ.setdefault('MPLCONFIGDIR',str(self.root/'.venv/matplotlib'))
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        paths=[]
        def bar(values,title,name,ylabel='Articles'):
            fig,ax=plt.subplots(figsize=(11,5));values.plot.bar(ax=ax,color='#277c94');ax.set_title(title);ax.set_ylabel(ylabel)
            fig.tight_layout();p=self.eval/(name+'.png');fig.savefig(p,dpi=150);plt.close(fig);paths.append(str(p))
        # Collection plots cover every collected metadata row; heatmap covers verified-date rows only.
        frame=pd.DataFrame(json.loads((self.raw/'articles_metadata.json').read_text()))
        frame['date_status']=frame.date_verified.map({True:'Official publication date',False:'Provider date unverified'})
        frame['publication_date_utc']=pd.to_datetime(frame.published_at,utc=True).dt.date
        for group,title,name in [('source_country','Collected metadata by publisher country','country_article_counts'),
                ('source_name','Collected metadata by publisher','source_article_counts'),
                ('publication_date_utc','Publication dates: official vs unverified provider dates (UTC)','publication_dates')]:
            values=frame.groupby([group,'date_status']).size().unstack(fill_value=0)
            fig,ax=plt.subplots(figsize=(11,5));values.plot.bar(stacked=True,ax=ax)
            ax.set_title(title);ax.set_ylabel('Metadata articles');ax.legend(fontsize=8)
            fig.tight_layout();p=self.eval/(name+'.png');fig.savefig(p,dpi=150);plt.close(fig);paths.append(str(p))
        fig,ax=plt.subplots(figsize=(9,8));im=ax.imshow(self.semantic,vmin=0,vmax=1,cmap='viridis');ax.set_title('Local MiniLM cosine similarity (verified-date metadata)');ax.set_xlabel('Article index');ax.set_ylabel('Article index');fig.colorbar(im,ax=ax)
        p=self.eval/'semantic_similarity_heatmap.png';fig.tight_layout();fig.savefig(p,dpi=150);plt.close(fig);paths.append(str(p))
        clusters=pd.DataFrame([e.model_dump()for e in self.events]).set_index('event_id')
        shown=clusters.sort_values('article_count',ascending=False).head(20)
        bar(shown.article_count,'Articles per event candidate (largest 20)','cluster_article_counts')
        bar(shown.country_count,'Publisher countries per event candidate','cluster_country_diversity','Countries')
        ranks=self.rankings.head(10).set_index('event_id')
        bar(ranks.ranking_score,'Heuristic ranking score (not truth / social importance)','event_ranking_scores','Score [0,1]')
        fig,ax=plt.subplots(figsize=(9,5))
        for method,g in self.comparison.groupby('method'):
            ax.plot(g.threshold,g.cross_country_clusters,marker='o',label=method)
        ax.set_xlabel('Provisional similarity threshold');ax.set_ylabel('Cross-country candidate clusters');ax.set_title('Threshold sensitivity (no gold accuracy)');ax.legend(fontsize=8)
        p=self.eval/'threshold_sensitivity.png';fig.tight_layout();fig.savefig(p,dpi=150);plt.close(fig);paths.append(str(p))
        return paths
