"""Heuristic visibility ranking, independent from evidence eligibility."""
import math
import pandas as pd


def rank_events(events, articles, as_of):
    by_id={a.article_id:a for a in articles}
    def origins(event):
        return len({('wire:' + by_id[i].wire_service) if by_id[i].wire_service else ('publisher:' + by_id[i].source_id) for i in event.article_ids})
    source_den=max([origins(e) for e in events]+[1])
    country_den=max([e.country_count for e in events]+[1])
    rows=[]
    for event in events:
        newest=max(by_id[i].published_at for i in event.article_ids)
        age=max(0,(as_of-newest).total_seconds()/86400)
        # Unknown independence earns no independence bonus. Count known wire origins once.
        confirmed=event.independent_source_count
        diversity=origins(event)/source_den
        if confirmed is not None:
            diversity=(diversity + min(1,confirmed/source_den))/2
        country=event.country_count/country_den
        recency=math.exp(-age/7)
        coherence=event.similarity_score if event.article_count>1 else 0
        score=.30*diversity+.25*country+.25*recency+.20*coherence
        rows.append(event.model_dump()|{'source_diversity_component':diversity,'country_diversity_component':country,
            'recency_component':recency,'coherence_component':coherence,'ranking_score':score,
            'independence_score_status':'unknown_no_bonus'if confirmed is None else 'confirmed_count_capped',
            'distinct_metadata_origin_units':origins(event),
            'analysis_eligible':event.analysis_ready,'ranking_interpretation':'heuristic_visibility_not_truth_or_social_importance'})
    return pd.DataFrame(rows).sort_values(['tier','ranking_score'],ascending=[True,False]).reset_index(drop=True) if rows else pd.DataFrame()


def select_top_events(rankings, limit=5):
    if rankings.empty:
        return []
    return rankings[rankings['tier'].isin(['A','B'])].head(limit).to_dict(orient='records')
