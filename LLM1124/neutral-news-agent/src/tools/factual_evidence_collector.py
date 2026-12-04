"""Dynamic Track B search with metadata/content/rights kept separate."""
from datetime import datetime,timezone,timedelta
import hashlib,json,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
from schemas.factual_evidence import FactualEvidence
from tools.tavily_search import TavilyBudget
from tools.evidence_safety import safe_save,EvidenceSearchClient
from tools.news_search import domain_allowed,canonical_url,run_lock
from tools.rss_collector import OfficialCollector,parse_date
from agents.event_expansion import ExpansionBudget,event_query
from tools.reliefweb_client import ReliefWebClient,reports_payload

class Phase06Budget(ExpansionBudget):
    LIMITS={'openai_analysis':8,'openai_web_search':3,'search':5,'extract':2,'reliefweb':10}
    def run(self,kind,key,params,action):
        if kind not in self.LIMITS:raise ValueError('Unauthorized request kind')
        with run_lock(self.path.with_suffix('.lock')):
            records=json.loads(self.path.read_text())if self.path.exists()else[]
            old=next((r for r in records if r['kind']==kind and r['key']==key),None)
            if old:
                if old['parameters']!=params:raise ValueError('Existing request parameters differ')
                return old
            if sum(r['kind']==kind for r in records)>=self.LIMITS[kind]:raise RuntimeError('Request budget exhausted')
            record={'kind':kind,'key':key,'parameters':params,'status':'started','metadata':None};records.append(record);safe_save(self.path,records)
            metadata=action();record.update(status='completed'if metadata.get('success')else'failed',metadata=metadata);safe_save(self.path,records);return record

def source_for_url(url,sources):
    return next((s for s in sources if domain_allowed(url,s['domain'])),None)

def can_send_external(items):
    return bool(items)and all(i.external_api_permission=='allowed'and i.processing_permission=='allowed'for i in items)

class FactualEvidenceCollector:
    def __init__(self,root,out,sources):
        self.root,self.out,self.sources=Path(root),Path(out),sources
        self.budget=Phase06Budget(self.out/'phase06_api_ledger.json')

    def access_review(self):
        path=self.out/'source_access_review.json'
        if path.exists():return json.loads(path.read_text())
        def one(source):
            client=OfficialCollector();url=source['homepage']
            result={'source_id':source['source_id'],'source_name':source['name'],'url':url,'status':'started','content_rights':'unknown'}
            if not client.allowed(url):result['status']='robots_disallowed_or_unverified'
            else:
                try:
                    response=client.session.head(url,timeout=(5,12),allow_redirects=False)
                    result.update(status='head_only_no_content_license_implied',http_status=response.status_code)
                except Exception as e:result.update(status='network_error',error_type=type(e).__name__)
            return result
        # Pre-reserve review: interruption does not trigger automatic repeat requests.
        safe_save(path,[{'source_id':s['source_id'],'status':'started_no_retry'}for s in self.sources])
        result=list(ThreadPoolExecutor(4).map(one,self.sources));safe_save(path,result);return result

    def queries(self,events,articles):
        queries=[]
        for event in events:
            generated=event_query(event,articles)
            features=generated['actions']
            group='government_military'if 'troop_deployment'in features else'government_political'
            for route in(group,'wire_and_open_news'):
                domains=[s['domain']for s in self.sources if route in s['routes']]
                queries.append({'event_id':event.event_id,'query':generated['query'],'route':route,'domains':domains,'start_date':generated['start_date'],
                    'end_date':min(datetime.fromisoformat(generated['end_date']).date(),datetime.now(timezone.utc).date()).isoformat()})
        if events:
            generated=event_query(events[0],articles)
            queries.append({'event_id':events[0].event_id,'query':generated['query'],'route':'humanitarian_catalogue_fit_check',
                'domains':['reliefweb.int'],'start_date':generated['start_date'],'end_date':min(datetime.fromisoformat(generated['end_date']).date(),datetime.now(timezone.utc).date()).isoformat()})
        safe_save(self.out/'factual_search_queries.json',queries);return queries

    def collect(self,queries):
        load_dotenv(self.root/'.env',override=False)
        client=EvidenceSearchClient(os.environ.get('TAVILY_API_KEY'))
        usage=client.usage();guard=TavilyBudget.free_guard(usage,reserve=7)
        safe_save(self.out/'cost_preflight.json',{'usage':usage,'guard':guard,'expected_search_credits_max':5,'extract_reserve':2,
            'openai_analysis_expected_calls':0,'reason':'No supplied evidence has confirmed external API transmission permission.'})
        if not guard['allowed']:return [],{'status':'blocked_free_quota_unconfirmed'}
        evidence=[];quarantined=[]
        for index,query in enumerate(queries[:5]):
            params={'query':query['query'],'include_domains':query['domains'],'include_domains_mode':'restrict','topic':'general',
                'start_date':query['start_date'],'end_date':query['end_date'],'search_depth':'basic','auto_parameters':False,
                'include_raw_content':False,'include_answer':False,'include_published_date':True,'include_usage':True,'max_results':5}
            def consume(data):
                return {'documents':[{'title':r.get('title'),'url':r.get('url'),'provider_date':r.get('published_date')}for r in data.get('results',[])[:5]]}
            rec=self.budget.run('search',query['event_id']+':'+query['route'],params,lambda:client.post_metadata('search',params,consume))
            for doc in(rec.get('metadata')or{}).get('documents',[]):
                if not doc.get('title')or not doc.get('url'):continue
                if '[REDACTED]'in doc['url']:
                    quarantined.append({'title':doc['title'],'url':doc['url'],'reason':'Legacy redactor matched normal risk- URL slug; cannot reconstruct without original verified URL. No retry.'})
                    continue
                source=source_for_url(doc['url'],self.sources)
                if source is None:continue
                date,_=parse_date(doc.get('provider_date'))
                from agents.event_expansion import expanded_elements
                topic=expanded_elements(query['query']);headline=expanded_elements(doc['title'])
                relevance='metadata_topic_candidate_content_unverified'if topic['actors']&headline['actors']and topic['actions']&headline['actions']else'unrelated_or_insufficient_headline_context'
                evidence.append(FactualEvidence(evidence_id='b_'+hashlib.sha256((query['event_id']+str(canonical_url(doc['url']))).encode()).hexdigest()[:20],
                    event_id=query['event_id'],source_name=source['name'],source_type=source['source_type'],source_country=source.get('country'),
                    original_publisher=source['name'],document_title=doc['title'],document_url=doc['url'],published_at=date,
                    collected_at=datetime.now(timezone.utc).isoformat(),evidence_scope='search_document_metadata_only',relevance_status=relevance,
                    independence_status='unknown',origin_group=source.get('origin_group'),permission_evidence_url=source['terms_url'],
                    limitations=['Search title/date do not establish document contents or event identity. Search-service summaries are excluded.',
                        'Publisher content processing/storage/transmission rights not confirmed; evidence_text=null.']))
        safe_save(self.out/'quarantined_search_documents.json',quarantined)
        evidence=list({e.evidence_id:e for e in evidence}.values())
        evidence=self.acquire_authorized_contents(evidence,queries)
        rw=ReliefWebClient(os.environ.get('RELIEFWEB_APPNAME'),os.environ.get('RELIEFWEB_APPNAME_APPROVED')=='true',False)
        relief=[{'event_id':q['event_id'],'payload':reports_payload(q['query'],q['start_date'],q['end_date']),
            'result':rw.search({},self.budget,lambda _: {})}for q in queries if q['route'].startswith('government_')]
        safe_save(self.out/'reliefweb_execution.json',relief)
        return evidence,{'status':'metadata_search_completed_content_rights_unconfirmed','reliefweb_enabled':rw.enabled}

    def acquire_authorized_contents(self,evidence,queries):
        """Only reviewed document-license paths may fetch/store actual article content."""
        from agents.event_expansion import expanded_elements
        import trafilatura,re
        checkpoint=self.out/'licensed_content_checks.json'
        cache=json.loads(checkpoint.read_text())if checkpoint.exists()else[]
        for document in evidence:
            source=source_for_url(document.document_url,self.sources)
            if not source or not all(source.get(k)=='allowed'for k in('body_processing_permission','body_storage_permission')):continue
            old=next((x for x in cache if x['evidence_id']==document.evidence_id),None)
            if old:
                if old.get('document'):document=FactualEvidence.model_validate(old['document'])
                continue
            record={'evidence_id':document.evidence_id,'status':'started_no_retry'};cache.append(record);safe_save(checkpoint,cache)
            client=OfficialCollector();data,status=client.get(document.document_url,[source['domain']]);record['status']=status['status']
            if data and source.get('required_license_marker','__NO_REVIEWED_MARKER__')in data.decode(errors='replace'):
                text=trafilatura.extract(data,include_comments=False,include_tables=False)
                query=next(q for q in queries if q['event_id']==document.event_id)
                a,b=expanded_elements(query['query']),expanded_elements(document.document_title)
                related=bool(a['actors']&b['actors']and a['actions']&b['actions'])
                # Metadata dates remain unverified unless confirmed in the licensed document.
                from tools.article_evidence_v2 import parse_head_metadata
                end=data.lower().find(b'</head>');meta=parse_head_metadata(data[:end+7],document.document_url,source['domain'])if end>=0 else{}
                date=meta.get('published_at');date_day=date[:10]if date else None
                related=related and bool(date_day and query['start_date']<=date_day<=query['end_date'])
                if text and date_day and date_day>='2024-12-16':
                    document=document.model_copy(update={'evidence_text':text,'processing_permission':'allowed','storage_permission':'allowed',
                        'evidence_scope':'licensed_document_text','published_at':date,'relevance_status':'event_related_content_confirmed'if related else'content_event_identity_unconfirmed'})
                    document.limitations.append('Licensed document text extracted; metadata/action/date checks do not independently establish truth or originality.')
                    record.update(status='licensed_text_extracted',document=document.model_dump())
            safe_save(checkpoint,cache)
        updates={r['evidence_id']:FactualEvidence.model_validate(r['document'])for r in cache if r.get('document')}
        return [updates.get(e.evidence_id,e)for e in evidence]
