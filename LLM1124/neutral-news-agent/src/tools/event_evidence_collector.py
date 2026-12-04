"""Evidence scope and publisher metadata checks, without full-body retention."""
from datetime import datetime
from pathlib import Path
import json
from urllib.parse import urljoin
from tools.article_evidence_v2 import parse_head_metadata
from tools.news_search import domain_allowed, canonical_url
from tools.rss_collector import OfficialCollector
from tools.tavily_search import safe_save


def evidence_record(article):
    excerpt = article.description or article.available_excerpt
    usable = bool(excerpt and article.storage_permission == 'allowed')
    return {'article_id':article.article_id,'url':article.url,'source_name':article.source_name,'country':article.source_country,
        'evidence_level':'excerpt_only' if usable else 'metadata_only',
        'excerpt_words':len(excerpt.split()) if usable else 0,'excerpt_processing_permission':'allowed' if usable else 'unknown',
        'full_text_processing_permission':'unknown','full_text_storage_permission':'unknown','external_api_permission':article.external_api_permission,
        'permission_evidence_url':article.permission_evidence_url,'wire_service':article.wire_service,'independence_status':'unknown',
        'body_access_status':'not_requested_full_text_permission_unconfirmed','body_stored':False,
        'excerpt_content_analysis_usable':usable,'full_article_analysis_ready':False,
        'limitation':'Headline/excerpt does not represent whole-article framing; RSS license scope is not a full-article license.'}


def extract_allowed(source_policy):
    return all(source_policy.get(k)=='allowed' for k in ('body_access_permission','body_processing_permission','body_storage_permission'))


class PublisherMetadataVerifier:
    """One reserved head-only attempt per URL. No body processing or retries."""
    def __init__(self, path):
        self.path=Path(path);self.records=json.loads(self.path.read_text()) if self.path.exists() else []
        self.client=OfficialCollector()

    def verify(self, url, domain):
        old=next((r for r in self.records if r['url']==url),None)
        if old:return old
        record={'url':url,'status':'started','published_at':None,'canonical_url':None,'title':None,'body_access_status':'not_requested_head_only'}
        self.records.append(record);safe_save(self.path,self.records)
        if not domain_allowed(url,domain):
            record['status']='invalid_domain'
        elif not self.client.allowed(url):
            record['status']='robots_disallowed_or_unverified'
        else:
            try:
                current=url
                for _ in range(4):
                    if not domain_allowed(current,domain) or not self.client.allowed(current):
                        record['status']='redirect_domain_or_robots_rejected';break
                    with self.client.session.get(current,timeout=(5,20),stream=True,allow_redirects=False)as r:
                        record['http_status']=r.status_code
                        if r.status_code in (301,302,303,307,308):
                            current=urljoin(current,r.headers.get('Location',''));continue
                        if r.status_code!=200:
                            record['status']='http_'+str(r.status_code);break
                        head=bytearray()
                        for chunk in r.iter_content(1024):
                            head.extend(chunk);end=bytes(head).lower().find(b'</head>')
                            if end>=0:
                                meta=parse_head_metadata(bytes(head[:end+7]),current,domain)
                                record.update(status='publisher_head_verified',title=meta['title'],published_at=meta['published_at'],
                                    modified_at=meta['modified_at'],canonical_url=meta['publisher_canonical'],final_url=current,
                                    canonical_conflict=meta['canonical_conflict'],publication_conflict=meta['publication_metadata_conflict'])
                                break
                            if b'<body' in bytes(head).lower() or len(head)>131072:
                                record['status']='head_boundary_unconfirmed';break
                        else:record['status']='incomplete_head'
                        break
            except Exception as exc:
                # No exception message or response body may reach logs.
                record.update(status='metadata_fetch_failed',error_type=type(exc).__name__)
        safe_save(self.path,self.records)
        return record
