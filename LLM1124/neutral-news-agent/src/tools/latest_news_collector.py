"""Latest metadata collection: official sources first, bounded optional search."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import pandas as pd
from dotenv import load_dotenv
from schemas.news_article import NewsArticle
from tools.news_search import canonical_url, classify_content, domain_allowed, run_lock
from tools.tavily_search import TavilyRestClient, TavilyBudget, safe_save
from tools.rss_collector import OfficialCollector, parse_date


def is_relevant(title, settings):
    import re
    def matches(term):
        return bool(re.search(r'(?<!\w)' + re.escape(term.lower()) + r'(?!\w)', title.lower()))
    return any(matches(t) for t in settings['topic_keywords']) and any(matches(t) for t in settings['conflict_keywords'])


def deduplicate(rows):
    result, seen = [], set()
    # Prefer verified publication and fullest available official headline for same URL.
    rows = sorted(rows, key=lambda r: (r.date_verified, len(r.title)), reverse=True)
    for row in rows:
        key = row.canonical_url
        if key in seen:
            continue
        seen.add(key)
        result.append(row)
    return sorted(result, key=lambda r: (r.source_id, r.published_at or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)


def metadata_canonical(url):
    cleaned = canonical_url(url)
    if not cleaned:
        return None
    p = urlsplit(cleaned)
    params = [(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if k.lower() not in ('traffic_source','cmp') and not k.lower().startswith('at_')]
    return urlunsplit((p.scheme,p.netloc,p.path,urlencode(params),''))


class LatestNewsCollector:
    def __init__(self, root, as_of=None):
        self.root = Path(root)
        self.config = json.loads((self.root / 'configs/media_sources_v2.json').read_text())
        self.settings = self.config['collection']
        self.sources = [s for s in self.config['sources'] if s['enabled'] and s['role'] == 'event_discovery']
        self.as_of = as_of or datetime.now(timezone.utc)
        if self.as_of.tzinfo is None:
            raise ValueError('as_of must have timezone')
        self.day = self.as_of.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        self.out = self.root / 'data/raw/latest_news' / self.day
        self.out.mkdir(parents=True, exist_ok=True)
        self.started = time.perf_counter()
        self.official = []
        self.articles = []
        self.errors = []
        self.window_days = 7
        self.expansion_reason = None
        self.api_records = []
        state_path = self.out / 'run_context.json'
        if state_path.exists():
            state = json.loads(state_path.read_text())
            self.as_of = datetime.fromisoformat(state['as_of'])
        else:
            safe_save(state_path, {'as_of': self.as_of.isoformat(), 'timezone': 'Asia/Seoul', 'run_date': self.day})

    def probe_sources(self):
        checkpoint = self.out / 'official_metadata_checkpoint.json'
        if checkpoint.exists():
            self.official = json.loads(checkpoint.read_text())
            return self.access_table()
        def one(source):
            collector = OfficialCollector()
            result = collector.collect(source)
            result['http_audit'] = collector.audit
            safe_save(self.out / ('source_' + source['source_id'] + '_checkpoint.json'), result)
            return result
        # Reserve each source before request; interrupted sources are not retried.
        jobs, completed = [], []
        preflight_path = self.root / 'outputs/logs/latest_news_accessibility_preflight.json'
        preflight = json.loads(preflight_path.read_text()) if preflight_path.exists() else []
        preflight_map = {r['id']: r for r in preflight}
        for s in self.sources:
            p = self.out / ('source_' + s['source_id'] + '_checkpoint.json')
            if p.exists():
                completed.append(json.loads(p.read_text()))
            else:
                prior_probe = preflight_map.get(s['source_id'], {})
                if prior_probe.get('robots_allowed') is False or prior_probe.get('http_status') in (401, 403) or prior_probe.get('error_type'):
                    record = {'source_id': s['source_id'], 'tests': [{'status': 'preflight_block_or_network_failure_no_retry', 'preflight': prior_probe}], 'rows': []}
                    safe_save(p, record)
                    completed.append(record)
                    continue
                safe_save(p, {'source_id': s['source_id'], 'tests': [{'status': 'started_no_automatic_retry'}], 'rows': []})
                jobs.append(s)
        with ThreadPoolExecutor(max_workers=4) as pool:
            completed.extend(pool.map(one, jobs))
        self.official = completed
        safe_save(checkpoint, self.official)
        return self.access_table()

    def access_table(self):
        return pd.DataFrame([{'source': next(s['name'] for s in self.sources if s['source_id'] == r['source_id']),
             'metadata_rows': len(r['rows']), 'endpoint_statuses': [x['status'] for x in r['tests']]} for r in self.official])

    def article(self, row, source):
        url = row.get('url') or ''
        domains = source.get('article_domains', [source['domain']])
        if not any(domain_allowed(url, d) for d in domains):
            self.errors.append({'source_id': source['source_id'], 'url': url, 'reason': 'invalid_or_cross_domain_url'})
            return None
        published = datetime.fromisoformat(row['published_at']) if row.get('published_at') else None
        relevant = is_relevant(row.get('title', ''), self.settings)
        kind = classify_content(url, row.get('title'))
        status = 'matched_topic_headline_not_fact_verified' if relevant else 'off_topic_or_insufficient_headline_context'
        description = row.get('description') if source.get('rss_description_permission') == 'allowed' and str(row.get('collection_method', '')).startswith('official_rss') else None
        return NewsArticle(article_id=hashlib.sha256(canonical_url(url).encode()).hexdigest()[:24],
            source_id=source['source_id'], source_name=source['name'], source_country=source['country'], source_type=source['source_type'],
            title=row['title'], url=url, canonical_url=metadata_canonical(url), published_at=published, collected_at=self.as_of,
            description=description, text_availability='title_and_authorized_rss_description' if description else 'title_only',
            evidence_scope='headline_and_feed_description' if description else 'headline_metadata_only',
            date_verified=row.get('date_verified', False), relevance_status=status, collection_method=row['collection_method'],
            processing_permission='unknown', storage_permission='allowed' if description else 'unknown', external_api_permission='unknown',
            permission_evidence_url=source.get('terms_url') or source['homepage'], wire_service=row.get('wire_service'),
            date_basis=row.get('date_basis'), timezone_basis=row.get('timezone_basis'), article_type=kind)

    def collect(self):
        source_map = {s['source_id']: s for s in self.sources}
        pool = [self.article(row, source_map[record['source_id']]) for record in self.official for row in record['rows']]
        pool = deduplicate([r for r in pool if r])
        def eligible(days):
            rows = []
            counts = {}
            for article in sorted(pool, key=lambda a:a.published_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
                if not article.published_at or not self.as_of - timedelta(days=days) <= article.published_at <= self.as_of:
                    continue
                if not article.relevance_status.startswith('matched') or article.article_type in self.settings['excluded_article_types']:
                    continue
                if counts.get(article.source_id, 0) >= self.settings['max_articles_per_source']:
                    continue
                counts[article.source_id] = counts.get(article.source_id, 0) + 1
                rows.append(article)
            return rows
        self.articles = eligible(7)
        if len(self.articles) < self.settings['target_articles'] or len({a.source_country for a in self.articles}) < 3:
            self.window_days = 30
            self.expansion_reason = f'7-day candidates {len(self.articles)} below target {self.settings["target_articles"]} or country coverage below 3; reused existing official metadata only.'
            self.articles = eligible(30)
        selected = {a.article_id for a in self.articles}
        for a in pool:
            if a.article_id not in selected:
                reason = ('publication_unverified' if not a.published_at else 'future_publication_rejected' if a.published_at > self.as_of else 'outside_window_offtopic_type_or_source_cap')
                self.errors.append({'source_id': a.source_id, 'url': a.url, 'reason': reason})
        safe_save(self.out / 'unselected_metadata.json', [a.model_dump(mode='json') for a in pool if a.article_id not in selected])
        return self.table()

    def supplementary_search(self):
        if len(self.articles) >= self.settings['target_articles'] and len({a.source_country for a in self.articles}) >= 3:
            return {'status': 'skipped', 'reason': 'official_metadata_already_meets_volume_and_country_targets', 'tavily_requests': 0, 'openai_requests': 0}
        load_dotenv(self.root / '.env', override=False)
        if not os.environ.get('TAVILY_API_KEY'):
            return {'status': 'skipped', 'reason': 'Tavily_key_missing_OpenAI_not_automatically_called'}
        client = TavilyRestClient(os.environ['TAVILY_API_KEY'])
        usage = client.usage()
        guard = TavilyBudget.free_guard(usage, reserve=10)
        if not guard['allowed']:
            return {'status': 'blocked', 'reason': 'insufficient_confirmed_free_quota', 'guard': guard}
        ledger = self.out / 'supplementary_search_ledger.json'
        with run_lock(ledger.with_suffix('.lock')):
            records = json.loads(ledger.read_text()) if ledger.exists() else []
            counts = {s['source_id']:sum(a.source_id == s['source_id'] for a in self.articles) for s in self.sources}
            for source in self.sources:
                if len(self.articles) >= self.settings['target_articles'] and len({a.source_country for a in self.articles}) >= 3:
                    break
                if counts[source['source_id']] >= 5:
                    continue
                prior = next((r for r in records if r['source_id'] == source['source_id']), None)
                if prior is None:
                    if len(records) >= min(10, self.settings['max_tavily_requests']):
                        break
                    params = {'query': 'Latest Middle East conflict Gaza Israel Palestine Lebanon Iran Syria Yemen Red Sea ceasefire humanitarian aid regional security news',
                        'topic': 'news', 'search_depth': 'basic', 'auto_parameters': False, 'include_domains':[source['domain']],
                        'max_results':20,'start_date':(self.as_of-timedelta(days=self.window_days)).date().isoformat(),'end_date':self.as_of.date().isoformat(),
                        'include_answer':False,'include_raw_content':False,'include_published_date':True,'include_usage':True}
                    prior = {'source_id':source['source_id'],'parameters':params,'status':'started'}
                    records.append(prior); safe_save(ledger, records)
                    def consume(data):
                        rows=[]
                        for r in data.get('results',[])[:20]:
                            date,tz=parse_date(r.get('published_date'))
                            rows.append({'title':r.get('title'), 'url':r.get('url'), 'published_at':date,'date_verified':False,
                                'date_basis':'Tavily_published_date_unverified','timezone_basis':tz,'description':None,'collection_method':'tavily_search'})
                        return {'rows':rows}
                    prior['metadata']=client.post_metadata('search',params,consume)
                    prior['status']='completed' if prior['metadata'].get('success') else 'failed'
                    safe_save(ledger,records)
                for row in (prior.get('metadata') or {}).get('rows',[]):
                    if not row.get('title') or counts[source['source_id']] >= 20:
                        continue
                    a=self.article(row,source)
                    if a and a.published_at and self.as_of-timedelta(days=self.window_days)<=a.published_at<=self.as_of and a.relevance_status.startswith('matched') and a.article_type not in self.settings['excluded_article_types']:
                        self.articles.append(a);counts[source['source_id']]+=1
            self.api_records=records
            self.articles=deduplicate(self.articles)
        return {'status':'completed','tavily_requests':len(records),'openai_requests':0,'reported_credits':sum(((r.get('metadata')or{}).get('usage')or{}).get('credits',0)for r in records),'preflight':usage}

    def table(self):
        return pd.DataFrame([a.model_dump(mode='json') for a in self.articles])

    def save(self):
        df=self.table()
        safe_save(self.out/'articles_metadata.json',[a.model_dump(mode='json')for a in self.articles])
        df.to_csv(self.out/'articles_metadata.csv',index=False)
        summaries=[{'source_id':s['source_id'],'source_name':s['name'],'country':s['country'],
                    'article_count':sum(a.source_id==s['source_id'] for a in self.articles),
                    'date_verified_count':sum(a.source_id==s['source_id'] and a.date_verified for a in self.articles),
                    'collection_methods':sorted({a.collection_method for a in self.articles if a.source_id==s['source_id']})}for s in self.sources]
        pd.DataFrame(summaries).to_csv(self.out/'source_collection_summary.csv',index=False)
        safe_save(self.out/'collection_errors.json',self.errors + [{'source_id':r['source_id'],'endpoint':t}for r in self.official for t in r['tests']if t['status']!='ok'])
        safe_save(self.out/'permission_review.json',[{'source_id':s['source_id'],'source_name':s['name'],
            'permission_evidence_url':s.get('terms_url') or s['homepage'], 'rss_description_permission':s['rss_description_permission'],
            'full_article_processing_permission':'unknown','full_article_storage_permission':'unknown','external_api_permission':'unknown',
            'metadata_scope':'local research title/link/date; descriptions only for scoped RSS permission; no full-body archive or LLM analysis',
            'reason':s['selection_reason']}for s in self.sources])
        log={'run_date':self.day,'as_of':self.as_of.isoformat(),'window_days':self.window_days,'expansion_reason':self.expansion_reason,
             'article_count':len(self.articles),'source_count':len({a.source_id for a in self.articles}),'countries':sorted({a.source_country for a in self.articles}),
             'sources_attempted':len(self.sources),'source_metadata_success_rate':len({a.source_id for a in self.articles})/len(self.sources),
             'date_verified_count':sum(a.date_verified for a in self.articles),'tavily_requests':len(self.api_records),'openai_requests':0,'embedding_api_requests':0,
             'reported_credits':sum(((r.get('metadata')or{}).get('usage')or{}).get('credits',0)for r in self.api_records),
             'elapsed_seconds':round(time.perf_counter()-self.started,3),'automatic_retries':0,'full_bodies_stored':0,
             'http_request_count':sum(len(r.get('http_audit',[])) for r in self.official),'output_directory':str(self.out)}
        safe_save(self.root/'outputs/logs'/f'latest_news_collection_{self.day}.json',log)
        return log
