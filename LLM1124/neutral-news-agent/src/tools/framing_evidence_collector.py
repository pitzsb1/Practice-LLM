"""Scoped supplied-metadata reuse and permission-gated publisher field extraction."""
import hashlib,json
from lxml import html
from schemas.framing_evidence import FramingEvidence,FramingEvidenceItem

def text_key(text):return ' '.join((text or '').split())

def item(article_id,kind,text,url,method,basis,external='unknown',permission_url=None):
    return FramingEvidenceItem(evidence_id='a_'+hashlib.sha256((article_id+text_key(text)).encode()).hexdigest()[:20],text_type=kind,text=text_key(text),
        source_url=url,extraction_method=method,source_fields=[kind],processing_permission='allowed',storage_permission='allowed',external_api_permission=external,
        permission_evidence_url=permission_url,permission_basis=basis)

def deduplicate_items(items):
    result={}
    for i in items:
        key=text_key(i.text)
        if key in result:
            old=result[key];old.source_fields=list(dict.fromkeys(old.source_fields+i.source_fields))
        else:result[key]=i
    return list(result.values())

def evidence_level(items,full_text_confirmed=False):
    if not any(i.text_type=='headline'for i in items):return 'skipped'
    if full_text_confirmed and any(i.text_type=='full_article'for i in items):return 'A3'
    supplementary={'subheadline','section_heading','lead_paragraph','rss_description','available_excerpt','og_description','jsonld_description'}
    return 'A2'if any(i.text_type!='headline'and set(i.source_fields)&supplementary for i in items)else'A1'

def from_cached_article(article,event_id=None,local_metadata_authorized=False):
    items=[];limitations=['Publisher full-text license not established. No external API transmission authorized.',
        'Local headline reuse is explicitly requested project-input processing, not a publisher licence or unrestricted redistribution grant.']
    if local_metadata_authorized and article.title:
        items.append(item(article.article_id,'headline',article.title,article.url,'provided_project_metadata.title',
            'user_authorized_existing_project_headline_scope_only',permission_url=article.permission_evidence_url))
    if article.description and article.storage_permission=='allowed':
        items.append(item(article.article_id,'rss_description',article.description,article.url,'provided_authorized_rss.description',
            'previously_reviewed_RSS_scope_only',permission_url=article.permission_evidence_url))
    items=deduplicate_items(items)
    return FramingEvidence(article_id=article.article_id,event_id=event_id,source_id=article.source_id,source_name=article.source_name,
        source_country=article.source_country,source_type=article.source_type,published_at=article.published_at.isoformat()if article.published_at else None,
        canonical_url=article.canonical_url,headline=article.title if local_metadata_authorized else None,rss_description=article.description if any(i.text_type=='rss_description'for i in items)else None,
        evidence_items=items,evidence_scope=evidence_level(items),extraction_method=[i.extraction_method for i in items],
        processing_permission='allowed'if items else'unknown',storage_permission='allowed'if items else'unknown',external_api_permission='unknown',
        permission_evidence_url=article.permission_evidence_url,wire_service=article.wire_service,limitations=limitations)

def extract_head_fields(head,article_id,url,policy):
    """Preserve types: OG description is neither a subtitle nor a lead paragraph."""
    if policy.get('metadata_processing_permission')!='allowed'or policy.get('metadata_storage_permission')!='allowed':return []
    tree=html.fromstring(head);fields=[]
    for node in tree.xpath('//title'):
        fields.append(('html_title',node.text_content()))
    for node in tree.xpath('//meta[@content]'):
        label=(node.get('property')or node.get('name')or'').lower()
        kind={'og:title':'og_title','og:description':'og_description'}.get(label)
        if kind:fields.append((kind,node.get('content')))
    def json_fields(value):
        if isinstance(value,dict):
            for key,kind in [('headline','jsonld_headline'),('description','jsonld_description')]:
                if isinstance(value.get(key),str):fields.append((kind,value[key]))
            for child in value.get('@graph',[]):json_fields(child)
        elif isinstance(value,list):
            for child in value:json_fields(child)
    for node in tree.xpath('//script[@type="application/ld+json"]'):
        try:json_fields(json.loads(node.text or''))
        except ValueError:pass
    return deduplicate_items([item(article_id,k,t,url,'publisher_head.'+k,'reviewed_metadata_scope',policy.get('external_api_permission','unknown'),policy.get('permission_evidence_url'))for k,t in fields if text_key(t)])

def extract_body_fields(body,article_id,url,policy):
    if not all(policy.get(k)=='allowed'for k in('body_processing_permission','body_storage_permission')):return []
    tree=html.fromstring(body);fields=[]
    for kind,setting in [('subheadline','subtitle_xpath'),('section_heading','section_xpath'),('lead_paragraph','lead_xpath')]:
        if not policy.get(setting):continue
        for node in tree.xpath(policy[setting]):
            text=node.text_content()if hasattr(node,'text_content')else str(node)
            if text_key(text):fields.append(item(article_id,kind,text,url,'publisher_body.'+setting,'reviewed_body_scope',policy.get('external_api_permission','unknown'),policy.get('permission_evidence_url')))
    return deduplicate_items(fields)
