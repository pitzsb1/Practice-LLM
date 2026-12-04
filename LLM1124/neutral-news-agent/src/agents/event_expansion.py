"""Automatic event queries, persistent budget and strict expansion identity."""
from datetime import datetime,timedelta
import hashlib
import json
from pathlib import Path
import re
from agents.event_clustering import elements, normalize_title, FINE_PLACES
from tools.news_search import run_lock,domain_allowed
from tools.tavily_search import safe_save


def event_query(event, articles):
    members=[a for a in articles if a.article_id in event.article_ids]
    if not members:raise ValueError('Event has no observed members')
    title=event.representative_title
    features=elements(title)
    # Entirely derived from machine-discovered metadata; no user-supplied event name.
    return {'query':title+' '+ ' '.join(sorted(features['actors']))+' '+ ' '.join(x.replace('_',' ')for x in sorted(features['actions'])),
            'representative_title':title,'actors':sorted(features['actors']),'places':sorted(features['places']),
            'actions':sorted(features['actions']),'event_date':event.event_date,
            'start_date':(min(a.published_at for a in members)-timedelta(days=3)).date().isoformat(),
            'end_date':(max(a.published_at for a in members)+timedelta(days=3)).date().isoformat()}


def prioritize_events(events,articles,preferred_article_ids=()):
    by_id={a.article_id:a for a in articles}
    return sorted(events,key=lambda e:(bool(set(e.article_ids)&set(preferred_article_ids)),e.country_count>=2,
        max(by_id[i].published_at for i in e.article_ids),e.source_count),reverse=True)


class ExpansionBudget:
    LIMITS={'search':10,'extract':2,'openai_web_search':3}
    def __init__(self,path):self.path=Path(path)
    def run(self,kind,key,params,action):
        if kind not in self.LIMITS:raise ValueError('Unauthorized request kind')
        with run_lock(self.path.with_suffix('.lock')):
            records=json.loads(self.path.read_text())if self.path.exists()else[]
            old=next((r for r in records if r['kind']==kind and r['key']==key),None)
            if old:
                if old['parameters']!=params:raise ValueError('Existing request parameters differ')
                return old
            if sum(r['kind']==kind for r in records)>=self.LIMITS[kind]:raise RuntimeError('Request budget exhausted')
            r={'kind':kind,'key':key,'parameters':params,'status':'started','metadata':None}
            records.append(r);safe_save(self.path,records)
            data=action();r.update(status='completed'if data.get('success')else'failed',metadata=data)
            safe_save(self.path,records);return r


def expanded_elements(title):
    f=elements(title)
    t=normalize_title(title)
    extra={'troop_deployment':[r'\b(?:send|sends|sending|sent|deploy|deploys|deployment|dispatch)\b.*\b(?:troops|forces|military)\b',r'\b(?:troops|forces)\b.*\bsaudi\b'],
        'unity_government':[r'\bunity\b.*\b(?:government|coalition|cabinet|deal)\b'],
        'entry_denial':[r'\b(?:bar|bars|barred|denied|denies|ban|bans|banned)\b.*\b(?:entry|enter|un|rapporteur|albanese)\b']}
    for key,patterns in extra.items():
        if any(re.search(p,t)for p in patterns):f['actions'].add(key)
    for name in ('oxfam','unicef','albanese','eisenkot','netanyahu'):
        if re.search(r'\b'+name+r'\b',t):f['actors'].add(name)
    if re.search(r'\beizenkot\b',t):f['actors'].add('eisenkot')
    return f


def identity_check(seed,candidate,semantic,window_hours=168):
    a,b=expanded_elements(seed.title),expanded_elements(candidate.title)
    hours=abs((seed.published_at-candidate.published_at).total_seconds())/3600 if seed.published_at and candidate.published_at else None
    shared={k:a[k]&b[k]for k in a}
    city_conflict=bool(a['places']&FINE_PLACES and b['places']&FINE_PLACES and not(shared['places']&FINE_PLACES))
    action_conflict=bool(a['actions']and b['actions']and not shared['actions'])
    informative=shared['actors']-{'israel','iran','un','lebanon','saudi'}
    actions=shared['actions']
    # A generic Gaza attack lacks event identity without victim or specific-place evidence.
    generic_attack=bool(actions&{'airstrike','detention','settler_attack'}and not(shared['places']&FINE_PLACES)and not informative)
    anchor=bool(actions and (informative or shared['places']&FINE_PLACES or len(shared['actors'])>=2))
    accepted=bool(candidate.date_verified and seed.date_verified and hours is not None and hours<=window_hours and semantic>=.70 and anchor and not city_conflict and not action_conflict and not generic_attack)
    return {'same_event_candidate':accepted,'semantic_similarity':float(semantic),'hours_apart':hours,
        'shared_actors':sorted(shared['actors']),'shared_places':sorted(shared['places']),'shared_actions':sorted(actions),
        'city_conflict':city_conflict,'action_conflict':action_conflict,'generic_topic_only':generic_attack or not anchor,
        'date_verified':candidate.date_verified,'identity_status':'metadata_supported_candidate'if accepted else'uncertain_or_rejected',
        'human_verified':False,'basis':'actor_action_location_time_and_semantics_not_URL_presence_or_search_rank'}
