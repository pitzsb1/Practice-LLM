"""Bounded article-level licence discovery on the existing live graph."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
import requests

from agents.event_clustering import cluster_labels, make_events, similarity_matrices
from schemas.news_article import NewsArticle
from workflows.agent_runner import save
from workflows.automated_news import SharedBudget, utc, write_csv
from workflows.multi_source import MultiSourcePipeline

CAPS={'newsapi_ai':5,'openai':10,'gnews':0,'tavily':0,'http':60}
TOPIC=re.compile(r'\b(gaza|palestin\w*|israel\w*|lebanon|lebanese|yemen|houthi|iran\w*|syria\w*|hezbollah)\b',re.I)
THIRD_PARTY=re.compile(r'\b(?:associated press|reuters|agence france-presse|anadolu(?: agency)?|afp|republished from|originally (?:published|appeared) (?:on|in|by)|all rights reserved)\b',re.I)


def license_for(source, soup, author, body):
    settings=source['open_license']
    license_url='https://creativecommons.org/licenses/'+settings['license_path']+'/'
    links=[a.get('href','').lower().replace('http:','https:') for a in soup.select('a[href*="creativecommons.org/licenses/"]')]
    matching=any(x.rstrip('/')==license_url.rstrip('/') or x.startswith(license_url+'deed') for x in links)
    conflicting=any(x and not (x.rstrip('/')==license_url.rstrip('/') or x.startswith(license_url+'deed')) for x in links)
    wording=soup.get_text(' ',strip=True)
    explicit=('creative commons' in wording.casefold() or matching)
    # License text for a site/photograph alone does not authorize a syndicated article.
    third_party=bool(THIRD_PARTY.search(author+' '+body))
    author_ok=bool(author) and not bool(re.search(r'\b(news desk|staff and|agency)\b',author,re.I))
    marked=('this article is published under' in wording.casefold() if source['source_id']=='opendemocracy'
            else 'this work by middle east monitor' in wording.casefold() if source['source_id']=='memo'
            else 'creative commons attribution 3.0' in wording.casefold())
    licensed=bool(settings['eligible'] and matching and not conflicting and explicit and marked and author_ok and not third_party)
    permissions={name:'allowed' if licensed else 'unknown' for name in (
        'temporary_local_processing_allowed','external_llm_processing_allowed','derived_analysis_storage_allowed',
        'derived_analysis_display_allowed')}
    return {'license_name':'CC '+settings['license_path'].upper(),
            'license_url':license_url,'article_specific_license':licensed,
            'third_party_content_exception':third_party,
            'access_allowed':'allowed','raw_storage_allowed':'unknown','excerpt_display_allowed':'unknown',
            'author':author,'attribution_requirements':'저작자, 원문 링크, 라이선스와 변경 표시',
            'permission_evidence':source['policy_reference'],'permission_checked_at':source['policy_checked_at'],
            'limitations':source['limitations'],'permission_status':'confirmed' if licensed else
             'third_party_excluded' if third_party else 'article_rights_unconfirmed',**permissions}


def meta(soup,*names):
    for name in names:
        node=soup.find('meta',attrs={'property':name}) or soup.find('meta',attrs={'name':name})
        if node and node.get('content'):
            return node['content'].strip()
    return ''


def article_author(soup):
    name=meta(soup,'author','parsely-author','dc.creator','article:author')
    if name and not name.startswith('http'):
        return name
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            data=json.loads(node.string or '')
        except (TypeError,ValueError):
            continue
        entities=data if isinstance(data,list) else data.get('@graph',[data]) if isinstance(data,dict) else []
        for entity in entities:
            if not isinstance(entity,dict):
                continue
            kinds=entity.get('@type',[])
            kinds=[kinds] if isinstance(kinds,str) else kinds
            if not set(kinds or ())&{'Article','NewsArticle','BlogPosting','ReportageNewsArticle'}:
                continue
            authors=entity.get('author') or []
            authors=authors if isinstance(authors,list) else [authors]
            names=[a.get('name') if isinstance(a,dict) else a for a in authors]
            names=[s.strip() for s in names if isinstance(s,str) and s.strip() and not s.startswith('http')]
            if names:
                return ', '.join(names)
    node=soup.select_one('[rel=author], [itemprop=author], .entry-author, .author-name, .byline, .author')
    return node.get_text(' ',strip=True) if node else ''


class OpenLicensePipeline(MultiSourcePipeline):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.sources=[p for p in self.policies.values() if p.get('open_license')][:6]
        self.robots={}
        self.requests=[]
        self.pages={}
        self.matrix={}
        self.documents={}
        self.candidates=[]
        self.window=7
        self.session=requests.Session()

    def fetch(self,url,source,robots=True):
        parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.netloc!=source['official_domain']:
            return None
        if url in self.pages:
            return self.pages[url]
        sid=source['source_id']
        if robots:
            if sid not in self.robots:
                body=self.fetch(f'https://{parsed.netloc}/robots.txt',source,False)
                parser=RobotFileParser()
                if body is not None:
                    parser.parse(body.splitlines())
                self.robots[sid]=parser
            if not self.robots[sid].can_fetch('NO-OTHER-LAND',url):
                self.requests.append({'source_id':sid,'url':url,'status':'robots_unavailable_or_disallowed','http_request':False})
                return None
        try:
            self.budget.reserve('http')
        except RuntimeError:
            return None
        body=None
        status='request_error'
        try:
            response=self.session.get(url,timeout=(5,9),allow_redirects=False,
                headers={'User-Agent':'NO-OTHER-LAND/1.0 (local non-commercial research)'})
            status=response.status_code
            if status==200 and len(response.content)<3_000_000:
                body=response.text
        except requests.RequestException:
            pass
        self.requests.append({'source_id':sid,'url':url,'status':status,'http_request':True})
        self.pages[url]=body
        return body

    def listings(self):
        for source in self.sources:
            listing=source['open_license'].get('listing')
            if not listing:
                continue
            body=self.fetch(listing,source)
            if not body:
                continue
            soup=BeautifulSoup(body,'html.parser')
            seen=set()
            for link in soup.select('h2 a[href],h3 a[href],article a[href],a[href]'):
                url=urljoin(listing,link['href']).split('?')[0].split('#')[0]
                if url in seen or urlsplit(url).netloc!=source['official_domain']:
                    continue
                title=link.get_text(' ',strip=True)
                if not TOPIC.search(title) or len(title)<22:
                    continue
                parsed=urlsplit(url)
                if parsed.path.startswith(('/tag/','/category/','/-/','/topics/')):
                    continue
                seen.add(url)
                yield source,url,title
                if len(seen)>=(4 if source['open_license']['eligible'] else 1):
                    break

    def parse_article(self,source,url,listing_title):
        html=self.fetch(url,source)
        if not html:
            return
        soup=BeautifulSoup(html,'html.parser')
        title=meta(soup,'og:title') or listing_title
        author=article_author(soup)
        date=meta(soup,'article:published_time','datePublished','dc.date')
        if not date:
            time_node=soup.select_one('article time[datetime], time[datetime]')
            date=time_node.get('datetime') if time_node else ''
        if not date:
            path=urlsplit(url).path
            match=re.match(r'/(20\d\d)[/-]?(\d{2})[/-]?(\d{2})(?:/|-)',path)
            date='-'.join(match.groups()) if match else ''
        try:
            date=datetime.fromisoformat(date.replace('Z','+00:00'))
            date=date.replace(tzinfo=timezone.utc) if date.tzinfo is None else date
        except (ValueError,AttributeError):
            return
        if not self.now-timedelta(days=90)<=date<=self.now:
            return
        section=soup.select_one('.entry-content, .article-body, .article__content, [itemprop=articleBody], article')
        paragraphs=[] if section is None else [p.get_text(' ',strip=True) for p in section.select('p')
            if not p.find_parent(['blockquote','figure','aside','footer']) and len(p.get_text(' ',strip=True))>45]
        editorial='\n'.join(paragraphs[:5])
        full='\n'.join(paragraphs)
        permissions=license_for(source,soup,author,full)
        aid=hashlib.sha256(url.encode()).hexdigest()[:24]
        self.matrix[aid]={'article_id':aid,'article_url':url,'source_name':source['source_name'],
            'source_country':source['country'],'source_type':'press',**permissions}
        row=NewsArticle(article_id=aid,source_id=source['source_id'],source_name=source['source_name'],
            source_country=source['country'],source_type='press',title=title,url=url,canonical_url=url,
            published_at=date,collected_at=self.now,collection_method='official_open_license_index',
            date_verified=True,relevance_status='metadata_topic',text_availability='partial_article' if editorial else 'title_only')
        self.documents[aid]=(row.model_dump(mode='json'),editorial if permissions['article_specific_license'] else '')

    def collection(self):
        for source,url,title in self.listings():
            self.parse_article(source,url,title)
        self.rows=[r for r,_ in self.documents.values()]
        return len(self.rows)

    def discovery(self):
        articles=[NewsArticle.model_validate(row) for row,_ in self.documents.values()]
        self.events=[]
        self.clusters=[]
        self.listing=[]
        for window in (7,30,90):
            self.window=window
            eligible=[a for a in articles if self.now-a.published_at<=timedelta(days=window)]
            if len({a.source_id for a in eligible})<2:
                continue
            _,_,similarity,*_=similarity_matrices(eligible,self.root/'.venv/models/all-MiniLM-L6-v2')
            clusters=make_events(eligible,cluster_labels(similarity,.70),similarity,'open_license_identity')
            by_id={a.article_id:a for a in eligible}
            for event in clusters:
                value=event.model_dump() if hasattr(event,'model_dump') else event
                valid=[aid for aid in value['article_ids'] if self.matrix[aid]['article_specific_license']
                       and self.documents[aid][1]]
                if value.get('source_count',0)<2:
                    continue
                candidate={'event_id':value['event_id'],'event_date':value['event_date'],'kind':'media_cluster',
                           'title':value['representative_title'],'article_ids':value['article_ids'],
                           'article_count':len(value['article_ids']),'authorized_articles':len(valid),
                           'authorized_outlets':len({by_id[aid].source_id for aid in valid})}
                self.candidates.append(candidate)
            self.candidates=list({item['event_id']:item for item in self.candidates}.values())
            self.events=[x for x in self.candidates if x['authorized_outlets']>=2]
            if self.events:
                break
        return len(self.candidates)

    def ranking(self):
        self.selected=sorted(self.events,key=lambda x:(x['authorized_outlets'],x['authorized_articles']),reverse=True)[:2]
        self.focus=self.selected[0] if self.selected else None
        self.multi['selected_events']=self.selected
        return len(self.selected)

    def retrieval(self):
        if not self.focus:
            return 0
        for aid in self.focus['article_ids']:
            row,text=self.documents[aid]
            policy=self.matrix[aid]
            self.audit_articles[aid]={'article_id':aid,'event_id':self.focus['event_id'],'outlet':row['source_name'],
                'country':row['source_country'],'published_at':row['published_at'],'url':row['url'],
                'scope':'PARTIAL_ARTICLE','author':policy['author'],'license_url':policy['license_url'],
                'license_name':policy['license_name']}
            if text:
                self.content[aid]=(row,text,{'local':True,'external':True,'derived':True,'link':True})
        return len(self.content)

    def framing(self):
        super().framing()
        for name in ('media_comparison','article_framing_analyses'):
            for row in self.multi[name]:
                row['scope']='PARTIAL_ARTICLE'
        return len(self.multi['media_comparison'])

    def official_retrieval(self):
        return 0

    def content_validation(self):
        return len(self.content)

    def evidence_decision(self):
        self.decision='synthesis'
        return len(self.verdicts)


def run_open_license(root, progress=None):
    import fcntl
    from time import perf_counter
    from zoneinfo import ZoneInfo

    root=Path(root)
    logs=root/'outputs/logs'
    logs.mkdir(parents=True,exist_ok=True)
    with (logs/'automated_pipeline.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        budget=SharedBudget(logs/'open_license_validation_budget.json',CAPS)
        pipe=OpenLicensePipeline(root,budget,progress)
        started=perf_counter()
        status='completed'
        try:
            pipe.run()
        except Exception as exc:
            import traceback
            status='failed'
            pipe.errors.append({'stage':'open_license','reason':type(exc).__name__,
                                'node':traceback.extract_tb(exc.__traceback__)[-1].name})
        day=pipe.now.astimezone(ZoneInfo('Asia/Seoul')).date().isoformat()
        data=root/'data/processed/open_license_validation'/day
        evaluation=root/'outputs/evaluation/open_license_validation'/day
        matrix=list(pipe.matrix.values())
        authorized=[row for row in matrix if row['article_specific_license']]
        # No article copy is saved; research metadata and projected analysis only.
        articles=[{'article_id':aid,'source':row['source_name'],'country':row['source_country'],
                   'publication_date':row['published_at'],'url':row['url'],
                   'scope':'PARTIAL_ARTICLE' if text else 'METADATA_ONLY'}
                  for aid,(row,text) in pipe.documents.items()]
        private_fields=('source_id','source_name','country','source_type','policy_reference',
                        'policy_checked_at','limitations','open_license')
        sources=[{k:source[k] for k in private_fields} for source in pipe.sources]
        public_candidates=[{k:v for k,v in item.items() if k!='title'} for item in pipe.candidates]
        selected=[{k:v for k,v in item.items() if k!='title'} for item in pipe.selected]
        datasets={key:pipe.multi[key] for key in ('article_framing_analyses','media_comparison',
                   'source_origin_groups','verification_results','generated_briefings','publication_results')}
        datasets.update(source_license_registry=sources,article_permission_matrix=matrix,
                        collected_articles=articles,event_candidates=public_candidates,selected_events=selected)
        for filename,rows in datasets.items():
            save(data/(filename+'.json'),rows)
            save(data/pipe.run_id/(filename+'.json'),rows)
        levels=Counter(str(a['generation_level']) for a in pipe.generated)
        if pipe.focus and not pipe.generated:
            levels['0']=1
        summary={'run_id':pipe.run_id,'execution_status':status,'execution_mode':'live',
                 'completed_at':utc().isoformat(),'elapsed_seconds':round(perf_counter()-started,3),
                 'reviewed_sources':len(sources),'policy_reviewed_sources':len(sources),
                 'allowed_article_sources':len({a['source_name'] for a in authorized}),
                 'external_articles':sum(a['external_llm_processing_allowed']=='allowed' for a in matrix),
                 'displayable_articles':sum(a['derived_analysis_display_allowed']=='allowed' for a in matrix),
                 'collected_articles':len(articles),'metadata_candidates':len(articles),'discovered_events':len(pipe.candidates),
                 'selected_events':len(selected),'search_window_days':pipe.window,
                 'selected_articles':len(pipe.content),'outlets':len({row['outlet'] for row in pipe.audit_articles.values()}),
                 'countries':len({row['country'] for row in pipe.audit_articles.values()}),
                 'llm_success':pipe.stats['press_llm_success'],'framing_count':len(pipe.frames),
                 'local_analysis':sum(a.analysis_engine=='B_local_rules' for a in pipe.frames.values()),
                 'confirmed_independent_origins':max((r['confirmed_independent_origin_count'] for r in pipe.verdicts),default=0),
                 'statements':len(pipe.verdicts),'generation_level':max((a['generation_level'] for a in pipe.generated),default=0),
                 'levels':{str(i):levels[str(i)] for i in range(4)},
                 'publications':dict(Counter(r['action'] for r in pipe.multi['publication_results'] if r['action']!='withheld')),
                 'termination_reason':'no_cross_outlet_eligible_event' if not pipe.focus else 'completed_or_insufficient_independent_evidence'}
        costs=sum((u.get('input_tokens',0)*.75+u.get('output_tokens',0)*4.5)/1e6 for u in budget.usage)
        audit={'summary':summary,'history':pipe.trace,'scope':'Phase 12.3.2 · Live','data_day':day,
               'errors':pipe.errors,'http_requests':pipe.requests,
               'retrieval_attempts':pipe.search_history,
               'usage':{'requests':dict(budget.counts),'budget':CAPS,'cumulative':dict(budget.used),
                        'openai_usage':budget.usage,'estimated_cost_usd':costs}}
        save(logs/'open_license_validation_runs'/(pipe.run_id+'.json'),audit)
        save(logs/'open_license_validation_run.json',audit)
        write_csv(evaluation/'source_availability.csv',[{'source':s['source_name'],
            'articles':sum(a['source']==s['source_name'] for a in articles),
            'confirmed':sum(a['source_name']==s['source_name'] for a in authorized)} for s in sources])
        write_csv(evaluation/'license_validation.csv',matrix or [{'state':'no_article_license_evaluated'}])
        write_csv(evaluation/'article_coverage.csv',articles or [{'state':'no_article_collected'}])
        write_csv(evaluation/'framing_comparison.csv',datasets['media_comparison'] or [{'state':'no_valid_comparison'}])
        write_csv(evaluation/'verification_summary.csv',[{'state':k,'count':sum(r['verification_status']==k for r in pipe.verdicts)}
            for k in ('CORROBORATED','SINGLE_SOURCE_SUPPORTED','ATTRIBUTED_CLAIM','CONFLICTING','INSUFFICIENT_EVIDENCE','UNSUPPORTED')])
        write_csv(evaluation/'before_after_comparison.csv',[
            {'phase':'12.3','displayable_analysis':0,'llm_analysis':0,'independent_origins':0},
            {'phase':'12.3.1','displayable_analysis':0,'llm_analysis':0,'independent_origins':0},
            {'phase':'12.3.2','displayable_analysis':len(pipe.frames),
             'llm_analysis':summary['llm_success'],'independent_origins':summary['confirmed_independent_origins']}])
        write_csv(evaluation/'api_usage.csv',[{'service':k,'requests':v,'limit':CAPS[k]} for k,v in budget.counts.items()])
        return audit
