"""Read-only snapshots with explicit scope and event joins."""
from collections import Counter
from pathlib import Path
import csv
import json

from dashboard.permissions import allowed, brief_projection

ROOT = Path(__file__).resolve().parents[1]
DAY = '2026-11-30'
PROCESSED = ROOT / 'data/processed'
EVAL = ROOT / 'outputs/evaluation'
STATUSES = ('CORROBORATED','SINGLE_SOURCE_SUPPORTED','ATTRIBUTED_CLAIM',
            'CONFLICTING','INSUFFICIENT_EVIDENCE','UNSUPPORTED')


def read(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return default


def records(value):
    return [r for r in value if isinstance(r,dict)] if isinstance(value,list) else []


def obj(value):
    return value if isinstance(value,dict) else {}


def csv_rows(path):
    try:
        with path.open(encoding='utf-8-sig',newline='') as handle:
            return list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error):
        return []


def phase(name, file, default, day=DAY):
    return read(PROCESSED/name/day/file, default)


def public_news():
    """Only read the publisher-approved feed in public mode."""
    base = PROCESSED/'neutral_synthesis'
    paths = sorted(base.glob('????-??-??/app_ready_news.json'), reverse=True)
    latest = obj(read(paths[0], {})) if paths else {}
    return [brief_projection(r) for r in records(latest.get('news'))
            if allowed(r) and r.get('event_id') and r.get('neutral_title') and r.get('generation_level',0) in (1,2,3)]


def research_index():
    selected = records(phase('framing_comparison','selected_events.json',[]))
    # Different discovery runs can assign different IDs to similar events. Join by exact ID only.
    return [{'event_id':r.get('event_id'), 'event_date':r.get('event_date'),
             'neutral_title':('이스라엘 통합정부 협상 보도 연구' if r['event_id']=='event_c13e1ed69cd00ede'
                              else f"{r.get('event_date') or '날짜 미확인'} 중동 보도 연구"),
             'rank':r.get('ranking_score'), 'article_count':r.get('article_count'),
             'media_count':r.get('source_count'), 'country_count':r.get('country_count')}
            for r in selected if r.get('event_id')]


def discovery_stats():
    latest = records(phase('latest_news','v2/top_events.json',[]))
    articles = records(phase('latest_news','v2/articles_cleaned.json',[]))
    clusters = records(phase('latest_news','v2/event_clusters.json',[]))
    source_ids = {x.get('source_id') for x in articles if x.get('source_id')}
    countries = {x.get('source_country') for x in articles if x.get('source_country') not in (None,'Unknown','')}
    context = obj(read(ROOT/'data/raw/latest_news'/DAY/'run_context.json',{}))
    return {'events':len(clusters),'outlets':len(source_ids),'countries':len(countries),
            'as_of':f'{DAY} KST' if not context.get('run_date') else f"{context['run_date']} KST",
            'ranked_count':len(latest)}


def research_event(event_id):
    if event_id not in {r['event_id'] for r in research_index()}:
        return {}
    meta = [r for r in records(phase('framing_comparison','article_metadata.json',[]))
            if r.get('selected_event_id')==event_id]
    by_article = {r['article_id']:r for r in meta if r.get('article_id')}
    names = {aid:m.get('media_name') for aid,m in by_article.items()}
    analyses = [a for a in records(phase('framing_comparison','article_framing_analyses.json',[]))
                if a.get('event_id')==event_id and a.get('article_id') in by_article]
    origins = [r for r in csv_rows(PROCESSED/'framing_comparison'/DAY/'source_independence.csv')
               if r.get('article_id') in by_article]
    origin_map = {r['article_id']:r for r in origins}
    media = []
    for a in analyses:
        aid = a['article_id']
        m = by_article[aid]
        origin = origin_map.get(aid,{})
        policy = obj(m.get('phase07_permissions'))
        row = {'name':names[aid],'country':m.get('source_country'),
               'date':str(m.get('published_at') or '')[:10], 'scope':a.get('analysis_scope'),
               'wire':origin.get('wire_origin') or '미확인',
               'independence':origin.get('independence_status','independence_unknown'),
               'frame_counts':{k:v for k,v in obj(a.get('frame_signal_counts')).items() if isinstance(v,int)},
               'attribution_count':len(a.get('responsibility_attribution') or []),
               'uncertainty_count':len(a.get('uncertainty_expressions') or [])}
        if allowed(policy, research=True):
            row['title']=m.get('title')
        media.append(row)
    comparisons = [c for c in records(phase('framing_comparison','event_framing_comparisons.json',[]))
                   if c.get('event_id')==event_id]
    verified = [r for r in records(phase('cross_verification','verification_results.json',[]))
                if r.get('event_id')==event_id]
    relations = records(phase('cross_verification','statement_evidence_mapping.json',[]))
    ledger = []
    for r in verified:
        links = [a for a in relations if a.get('statement_id')==r.get('statement_id')
                 and a.get('relation')=='supports' and a.get('context_reviewed') and a.get('source_metadata_verified')]
        ledger.append({k:r.get(k) for k in ('statement_id','verification_status','attribution_status',
                                           'semantic_support_status','supporting_origin_count','evidence_completeness')}
                      | {'evidence_ids':sorted({a['evidence_id'] for a in links if a.get('evidence_id')}),
                         'origins':sorted({a['origin_id'] for a in links if a.get('origin_identity_confirmed') and a.get('origin_id')})})
    clusters = records(phase('cross_verification','statement_clusters.json',[]))
    statement_ids = {r['statement_id'] for r in verified}
    groups = [r for r in clusters if statement_ids.intersection(r.get('statement_ids',[]))]
    support = {r['statement_id'] for r in verified if r.get('verification_status')=='SINGLE_SOURCE_SUPPORTED'}
    noise_free = obj(phase('neutral_synthesis','neutral_news.json',{}))
    story = noise_free if noise_free.get('event_id')==event_id else {}
    validation = obj(phase('neutral_synthesis','generation_validation.json',{})) if story else {}
    pairs = csv_rows(EVAL/'framing_comparison'/DAY/'article_similarity_pairs.csv')
    similarity = [{'source':names[r['article_a']], 'target':names[r['article_b']], 'similarity':float(r['tfidf_similarity'])}
                  for r in pairs if r.get('article_a') in names and r.get('article_b') in names
                  and str(r.get('tfidf_similarity','')).replace('.','',1).isdigit()]
    return {'media':media,'status':dict(Counter(r['verification_status'] for r in verified)),
            'ledger':ledger,'cluster_count':len(groups),
            'unique_support':sum(bool(support.intersection(r.get('statement_ids',[]))) for r in groups),
            'independent':max((r.get('confirmed_independent_origin_count',0) for r in verified),default=0),
            'common_patterns':sum(len(c.get('common_information_candidates',[])) for c in comparisons),
            'similarity':similarity,
            'level':story.get('generation_level',0), 'display_permission':story.get('display_permission','unknown'),
            'citations_checked':sum(v is True for v in obj(validation.get('sentence_checks')).values()),
            'preview':brief_projection(story) if allowed(story,research=True) else None,
            'verified_count':len(verified)}


def automated_news():
    from src.workflows.korean_briefing import fingerprint, hangul
    from dashboard.labels import label, source_name
    feed = obj(read(PROCESSED/'automated_pipeline/feed.json',{}))
    localized = obj(read(PROCESSED/'automated_pipeline/korean_presentations.json',{}))
    policies = {row.get('source_id'): row for row in records(read(ROOT/'configs/source_registry.yaml', []))}
    output = []
    from urllib.parse import urlsplit
    from dashboard.permissions import safe_url
    for row in records(list(feed.values())):
        sources = records(row.get('sources'))
        def allowed_reference(ref):
            policy=policies.get(ref.get('source_id') or row.get('local_display_policy'),{})
            url=safe_url(ref.get('url'))
            return bool(url and policy.get('local_display_allowed')=='allowed' and
                (urlsplit(url).hostname or '').removeprefix('www.')==policy.get('official_domain','').removeprefix('www.'))
        if (row.get('execution_mode') != 'live' or not row.get('run_id')
                or row.get('publication_status') != 'validated_local'
                or row.get('display_permission') != 'allowed'
                or not row.get('validation', {}).get('rule_validation_passed')
                or row.get('generation_level') not in (1,2) or not sources
                or not all(map(allowed_reference,sources))
                or (row.get('generation_level')==2 and (row['verification_status']!='CORROBORATED'
                      or row.get('confirmed_independent_origin_count',0)<2))):
            continue
        translation=obj(localized.get(row['event_id']))
        sentences=records(translation.get('sentences'))
        valid=(translation.get('review')=='source_translation_review' and
               translation.get('fingerprint')==fingerprint(row) and
               hangul(translation.get('title','')) and hangul(translation.get('emphasis','')) and
               [x.get('citation_id') for x in sentences]==[c['generated_sentence_id'] for c in row['citations']
                                                         if c['generated_sentence_id']!='title'] and
               bool(sentences) and all(hangul(x.get('text','')) for x in sentences))
        attribution=source_name(sources[0]['name'])
        sources=[ref | {'name':source_name(ref['name']),'origin':source_name(ref['origin'])}
                 for ref in sources]
        if valid:
            sources[0]['emphasis']=translation['emphasis']
        output.append(row | {'editorial': True,'automated': True,
            'neutral_title':translation['title'] if valid else f'{attribution} 공식 발표 · {row["event_date"]}',
            'event_title':translation['title'] if valid else f'{attribution} 공식 발표',
            'neutral_brief':'\n'.join(x['text'] for x in sentences) if valid else '',
            'overview':translation['emphasis'] if valid else '한국어 브리핑을 준비 중입니다. 출처에서 공식 발표를 확인할 수 있습니다.',
            'localization_ready':bool(valid),'sources':sources,
            'region':', '.join(label(place.strip(),'중동') for place in row.get('region','').split(',')),
            'brief_method':'한국어 번역 및 원문 대조 완료' if valid else '',
            'verification_limitations':row.get('verification_limitations',[]) if row['generation_level']==2
             else ['기관의 발표 내용을 출처에 귀속했습니다. 발표의 사실관계는 독립 교차검증되지 않았습니다.']})
    return sorted(output,key=lambda row:row['event_date'],reverse=True)


def automation_run():
    return (obj(read(ROOT/'outputs/logs/data_bottleneck_resolution_run.json',{})) or
            obj(read(ROOT/'outputs/logs/multi_source_verification_run.json',{})) or
            obj(read(ROOT/'outputs/logs/automated_pipeline_run.json',{})))


def multi_source_results():
    run=obj(read(ROOT/'outputs/logs/multi_source_verification_run.json',{}))
    if not run:
        return {}
    path=PROCESSED/'multi_source_verification'/run['data_day']/run['summary']['run_id']
    return {'summary':run['summary'],
            'articles':records(read(path/'retrieved_articles.json',[])),
            'origins':records(read(path/'source_origin_groups.json',[])),
            'comparisons':records(read(path/'media_comparison.json',[])),
            'verifications':records(read(path/'verification_results.json',[]))}



def open_license_results():
    run=obj(read(ROOT/'outputs/logs/open_license_validation_run.json',{}))
    if not run:
        return {}
    path=PROCESSED/'open_license_validation'/run['data_day']/run['summary']['run_id']
    return {'run':run,'comparison':records(read(path/'media_comparison.json',[])),
            'verification':records(read(path/'verification_results.json',[]))}
