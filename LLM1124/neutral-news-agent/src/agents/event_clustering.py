"""Local event discovery. Clusters are reviewable candidates, never verified facts."""
from datetime import datetime
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.cluster import AgglomerativeClustering
from sklearn.metrics.pairwise import cosine_similarity
from schemas.news_event import NewsEvent
from tools.tavily_search import safe_save


ACTORS = {
    'israel': ['israel', 'israeli'], 'iran': ['iran', 'iranian', 'irgc'], 'hamas': ['hamas'],
    'hezbollah': ['hezbollah'], 'houthi': ['houthi', 'houthis'], 'pakistan': ['pakistan', 'pakistani'],
    'saudi': ['saudi'], 'netanyahu': ['netanyahu'], 'eisenkot': ['eisenkot'], 'albanese': ['albanese'],
    'un': ['un ', 'united nations'], 'trump': ['trump'], 'unrwa': ['unrwa'], 'lebanon': ['lebanese', 'lebanon']}
PLACES = {'gaza':['gaza'], 'west_bank':['west bank'], 'rafah':['rafah'], 'khan_younis':['khan younis','khan yunis'],
    'jericho':['jericho'], 'hebron':['hebron'], 'nablus':['nablus'], 'ramallah':['ramallah'], 'beirut':['beirut'],
    'lebanon':['lebanon'], 'iran':['iran'], 'tehran':['tehran'], 'saudi':['saudi arabia','kingdom'],
    'red_sea':['red sea'], 'hormuz':['hormuz'], 'kuwait':['kuwait'], 'yemen':['yemen'],
    'costa_rica':['costa rica'], 'mexico':['mexico'], 'syria':['syria'], 'damascus':['damascus']}
ACTIONS = {
    'troop_deployment':['send troops','sending troops','deploy troops','troop deployment','dispatch troops','troops to saudi','pakistani troops'],
    'unity_government':['unity government','unity deal','coalition talks','unity cabinet','unity coalition'],
    'entry_denial':['bars un','barred','denied entry','bans un','denies entry','blocked from entering'],
    'airstrike':['airstrike','air strike','strike','bombing','shelling','missile attack'],
    'detention':['detain','arrest','imprison'], 'ceasefire':['ceasefire','truce'],
    'humanitarian':['humanitarian','aid delivery','aid convoy','food aid','famine'],
    'settler_attack':['settler','colonist'], 'election':['election','ballot'],
    'maritime':['ship','vessel','tanker'], 'nuclear':['nuclear','uranium'], 'sanctions':['sanction']}
FINE_PLACES = {'rafah','khan_younis','jericho','hebron','nablus','ramallah','beirut','tehran','kuwait','costa_rica','mexico','damascus'}
GENERIC = {'gaza','israel','israeli','iran','iranian','palestine','palestinian','lebanon','lebanese','middle','east','war','news','says','said','new','latest','live','updates','saudi','arabia','houthi','hamas','hezbollah'}


def normalize_title(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', text).lower()))


def elements(text):
    t = normalize_title(text)
    def find(mapping):
        return {key for key, values in mapping.items() if any(re.search(r'\b' + re.escape(v.strip()) + r'\b',t) for v in values)}
    return {'actors': find(ACTORS), 'places': find(PLACES), 'actions': find(ACTIONS)}


def pair_evidence(first, second, semantic_score):
    a, b = elements(first.title), elements(second.title)
    hours = abs((first.published_at - second.published_at).total_seconds()) / 3600 if first.published_at and second.published_at else None
    shared = {k: sorted(a[k] & b[k]) for k in a}
    city_conflict = bool(a['places'] & FINE_PLACES and b['places'] & FINE_PLACES and not (a['places'] & b['places'] & FINE_PLACES))
    action_conflict = bool(a['actions'] and b['actions'] and not (a['actions'] & b['actions']))
    # 'Attack in Gaza' alone is not event identity. Need actor plus action and discriminative overlap.
    words_a = set(normalize_title(first.title).split()) - GENERIC
    words_b = set(normalize_title(second.title).split()) - GENERIC
    distinct = words_a & words_b
    anchored = bool(shared['actors'] and shared['actions'])
    if not anchored:
        anchored = semantic_score >= .82 and len(distinct) >= 3 and bool(shared['actors'] or (set(shared['places']) & FINE_PLACES))
    allowed = hours is not None and hours <= 72 and not city_conflict and not action_conflict and anchored
    return {'eligible': allowed, 'hours_apart': hours, 'shared_actors': shared['actors'], 'shared_places': shared['places'],
            'shared_actions': shared['actions'], 'discriminative_shared_tokens': sorted(distinct),
            'city_conflict': city_conflict, 'action_conflict': action_conflict,
            'basis': 'metadata_rule_guard_not_verified_event_identity'}


def similarity_matrices(articles, model_path):
    texts = [normalize_title(a.title) + (' ' + a.description if a.description else '') for a in articles]
    if not texts:
        raise ValueError('No actual metadata articles for clustering')
    tfidf = TfidfVectorizer(stop_words='english', ngram_range=(1,2), sublinear_tf=True).fit_transform(texts)
    baseline = cosine_similarity(tfidf)
    from sentence_transformers import SentenceTransformer
    started = time.perf_counter()
    model = SentenceTransformer(str(model_path), device='cpu', local_files_only=True, trust_remote_code=False)
    vectors = model.encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True)
    semantic = np.clip(vectors @ vectors.T, 0, 1)
    improved = .8 * semantic + .2 * baseline
    guards = {}
    for i in range(len(articles)):
        for j in range(i+1,len(articles)):
            proof = pair_evidence(articles[i], articles[j], float(semantic[i,j]))
            guards[(i,j)] = proof
            if not proof['eligible']:
                improved[i,j] = improved[j,i] = 0
            # Comparable temporal window for baseline; no semantic event guard.
            if proof['hours_apart'] is None or proof['hours_apart'] > 72:
                baseline[i,j] = baseline[j,i] = 0
    np.fill_diagonal(improved,1)
    return baseline, semantic, improved, guards, vectors, round(time.perf_counter()-started,3)


def cluster_labels(matrix, threshold):
    if not 0 < threshold < 1:
        raise ValueError('threshold must be between zero and one')
    if len(matrix) < 2:
        return np.zeros(len(matrix), dtype=int)
    distances = np.clip(1-matrix,0,1)
    np.fill_diagonal(distances,0)
    return AgglomerativeClustering(n_clusters=None,metric='precomputed',linkage='complete',distance_threshold=1-threshold).fit_predict(distances)


def make_events(articles, labels, similarity, method):
    result=[]
    for label in sorted(set(labels)):
        indices=[i for i,x in enumerate(labels) if x==label]
        members=[articles[i]for i in indices]
        pair_scores=[float(similarity[i,j])for i in indices for j in indices if i<j]
        representative=max(indices,key=lambda i:sum(similarity[i,j]for j in indices))
        countries=sorted({a.source_country for a in members})
        score=float(np.mean(pair_scores))if pair_scores else 0.0
        event=NewsEvent(event_id='event_'+hashlib.sha256('|'.join(sorted(a.article_id for a in members)).encode()).hexdigest()[:16],
            representative_title=articles[representative].title,event_date=min(a.published_at.date().isoformat()for a in members),
            article_ids=[a.article_id for a in members],article_count=len(members),source_count=len({a.source_id for a in members}),country_count=len(countries),
            independent_source_count=None,known_wire_origin_count=len({a.wire_service for a in members if a.wire_service}),
            source_countries=countries,similarity_score=score,clustering_method=method,
            clustering_confidence='medium_candidate' if len(members)>1 else 'unclassified_singleton',
            evidence_availability='authorized_feed_description_and_headlines' if any(a.description for a in members) else 'headline_metadata_only',
            analysis_ready=False,tier='A'if len(countries)>=3 else 'B'if len(countries)==2 else 'C')
        result.append(event)
    return result


def threshold_comparison(articles, baseline, improved):
    rows=[]
    for method,matrix,thresholds in [('tfidf_complete_linkage',baseline,[.25,.35,.45,.55]),('local_minilm_event_guard_complete_linkage',improved,[.55,.60,.65,.70,.75,.80])]:
        for t in thresholds:
            labels=cluster_labels(matrix,t)
            events=make_events(articles,labels,matrix,method)
            multi=[e for e in events if e.article_count>1]
            rows.append({'method':method,'threshold':t,'cluster_count':len(events),'singleton_count':sum(e.article_count==1 for e in events),
                         'multi_article_clusters':len(multi),'cross_country_clusters':sum(e.country_count>=2 for e in events),
                         'tier_a_clusters':sum(e.tier=='A'for e in events),'mean_multi_coherence':float(np.mean([e.similarity_score for e in multi]))if multi else None,
                         'evaluation_status':'descriptive_counts_no_gold_accuracy'})
    return pd.DataFrame(rows)


def review_pairs(articles, baseline, semantic, guards, limit=40):
    pairs=sorted(guards,key=lambda ij:semantic[ij],reverse=True)
    cross=[ij for ij in pairs if articles[ij[0]].source_country!=articles[ij[1]].source_country]
    rejected=[ij for ij in pairs if not guards[ij]['eligible']]
    selected=list(dict.fromkeys(cross[:limit//2]+rejected[:limit//4]+pairs[:limit]))[:limit]
    rows=[]
    for i,j in selected:
        first,second=articles[i],articles[j]
        rows.append({'article_id_a':first.article_id,'article_id_b':second.article_id,'title_a':first.title,'title_b':second.title,
            'source_a':first.source_name,'source_b':second.source_name,'country_a':first.source_country,'country_b':second.source_country,
            'url_a':first.url,'url_b':second.url,'published_at_a':first.published_at.isoformat(),'published_at_b':second.published_at.isoformat(),
            'semantic_similarity':float(semantic[i,j]),'tfidf_similarity':float(baseline[i,j]),'guard_eligible':guards[(i,j)]['eligible'],
            'guard_reason':json.dumps(guards[(i,j)],ensure_ascii=False),'review_label':None,'reviewer':None,
            'label_instructions':'same_event / different_event / uncertain; human review required; no invented gold labels'})
    return pd.DataFrame(rows)
