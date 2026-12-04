"""RAM-only article access and sentence retrieval, with a durable metadata-only API ledger."""
from datetime import datetime,timezone
from pathlib import Path
import time,json,re,hashlib
import requests
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from agents.content_framing_analysis import sentences,permission_satisfied
from agents.statement_verification import ACTION_PATTERNS,facets
from tools.news_content_quality import assess
from tools.content_independence import author_names,analyze_independence
from tools.news_search import canonical_url
from schemas.cross_verification import EvidenceRelation


class CrossEvidenceClient:
    def __init__(self,key,log,persist):self.key=key;self.log=log;self.persist=persist
    def request(self,kind,params,rid):
        if any(x['request_id']==rid for x in self.log['requests']):return None
        if not self.key or self.log.get('stopped') or len(self.log['requests'])>=10:return None
        if kind!='usage' and self.log.get('remaining_tokens',0)<1:return None
        row={'request_id':rid,'service':'newsapi_ai','kind':kind,'parameters':params,'status':'reserved','requested_at':datetime.now(timezone.utc).isoformat()};self.log['requests'].append(row);self.persist();t=time.perf_counter()
        try:
            endpoint={'usage':'usage','details':'article/getArticle','search':'article/getArticles'}[kind]
            response=requests.post('https://eventregistry.org/api/v1/'+endpoint,json=params|{'apiKey':self.key},timeout=(8,50),allow_redirects=False);row.update(http_status=response.status_code,seconds=round(time.perf_counter()-t,3));data=response.json()
            if response.status_code!=200 or data.get('error'):
                row['status']='failed';self.log['stopped']=True;self.log['errors'].append({'request_id':rid,'http_status':response.status_code,'reason':'HTTP_or_API_failure_no_retry'});return None
            row['status']='completed'
            if kind=='usage':row['usage']={k:data[k] for k in ['availableTokens','usedTokens'] if k in data};self.log['remaining_tokens']=max(0,data.get('availableTokens',0)-data.get('usedTokens',0))
            else:self.log['remaining_tokens']-=1
            return data
        except Exception as ex:
            row.update(status='failed',seconds=round(time.perf_counter()-t,3),error_type=type(ex).__name__);self.log['stopped']=True;return None
        finally:self.persist()


def unpack_details(data):
    result={}
    for uri,value in (data or {}).items():
        if isinstance(value,dict):
            a=value.get('info') or value
            if isinstance(a,dict) and a.get('title'):result[str(a.get('uri') or uri)]=a
    return result


def article_record(meta,article,prior_word_count=None):
    text=article.get('body') or '';quality=assess(meta['title'],text);url_ok=canonical_url(article.get('url',''))==canonical_url(meta['url']);date=article.get('dateTimePub') or article.get('dateTime');date_ok=bool(date and str(date)[:10]==str(meta.get('published_at',''))[:10]);title_terms=set(re.findall(r'\w+',meta['title'].lower()));new_terms=set(re.findall(r'\w+',(article.get('title') or '').lower()));title_ok=len(title_terms&new_terms)/max(1,len(title_terms|new_terms))>=.5
    changed=prior_word_count is not None and prior_word_count!=quality['word_count']
    version={'version_id':str(article.get('uri'))+':retrieved:'+datetime.now(timezone.utc).isoformat(),'provider_article_id':article.get('uri'),'provider_modified_at':article.get('dateTimeMod'),'metadata_identity_match':bool(url_ok and date_ok and title_ok),'prior_word_count':prior_word_count,'current_word_count':quality['word_count'],'content_version_status':'change_signal_detected_new_version' if changed else 'same_document_identity_but_exact_content_equality_unverifiable','exact_previous_content_equality':None,'reason':'Phase07 saved no body/hash/version snapshot; matching metadata or lengths is not equality proof'}
    policy=meta.get('phase07_permissions') or meta.get('permissions') or {};allowed=permission_satisfied(policy,'temporary_processing_permission');eligible=bool(quality['content_quality_passed'] and url_ok and date_ok and title_ok and allowed)
    return {'meta':meta,'text':text,'authors':author_names(article.get('authors')),'version':version,'quality':quality,'eligible':eligible,'source_type':'official_statement' if re.search(r'\.gov(?:\.|/)|\.gov\.il',meta['url']) else 'news_media','original_article_uri':article.get('originalArticle')}


def origin_review(items,model):
    base,pairs,tfidf,semantic=analyze_independence(items,model);byid={x['article_id']:x for x in base};strong_pairs=[]
    for pair in pairs:
        a,b=byid[pair['article_a']],byid[pair['article_b']]
        same_wire=bool(a['wire_origin'] and a['wire_origin']==b['wire_origin'])
        same_report=bool(same_wire and (pair['shared_sentence_fraction_of_shorter']>=.45 or (pair['tfidf_similarity']>=.75 and pair['minilm_chunk_mean_similarity']>=.85)))
        pair.update(same_wire=same_wire,confirmed_same_report_pattern=same_report)
        if same_report:strong_pairs.extend([a['article_id'],b['article_id']])
    output=[]
    for row,item in zip(base,items):
        if row['article_id'] in strong_pairs:status='confirmed_shared_origin'
        elif row['wire_origin'] or row['independence_status']=='probable_duplicate':status='probable_shared_origin'
        else:status='independence_unknown'
        # Editorial source identity and independent original reporting are different attributes.
        output.append(row|{'origin_status':status,'origin_id':'wire:'+row['wire_origin'] if row['wire_origin'] else row['dependence_group'],'origin_identity_confirmed':bool(row['wire_origin']),'confirmed_independent_origin':False,'same_wire_is_not_automatically_same_report':True,'source_type':item['source_type'],'url':item['meta']['url'],'title':item['meta']['title'],'published_at':item['meta']['published_at'],'provider_article_id':item['meta']['provider_article_id'],'version':item['version'],'official_announcement_truth_confirmed':False,'shared_primary_source_status':'not_confirmed_from_attribution_alone','provider_original_article_uri':item.get('original_article_uri')})
    # An uncredited copy tied to a wire must not become an extra independent origin.
    for row in output:
        peers=[p for p in output if p['dependence_group']==row['dependence_group'] and p['wire_origin']]
        if not row['wire_origin'] and peers:row['origin_id']=peers[0]['origin_id'];row['origin_status']='probable_shared_origin'
    return output,pairs,tfidf,semantic


class SentenceRetriever:
    def __init__(self,items,model):
        self.items=items;self.model=model;self.candidates=[]
        for item in items:
            spans=sentences(item['text'])
            for i,(start,end,text) in enumerate(spans):
                if len(text.split())<5:continue
                self.candidates.append({'item':item,'index':i,'start':start,'end':end,'text':text,'context_indices':list(range(max(0,i-1),min(len(spans),i+2))),'context_text':[spans[k][2] for k in range(max(0,i-1),min(len(spans),i+2)) if k!=i]})
        if self.candidates:
            texts=[x['text'] for x in self.candidates];self.vectors=model.encode(texts,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False);self.vectorizer=TfidfVectorizer(stop_words='english',ngram_range=(1,2),sublinear_tf=True);self.tfidf=self.vectorizer.fit_transform(texts)
    def retrieve(self,statement,top_k=8):
        if not self.candidates:return []
        query=' '.join([*statement.subject_candidates,statement.subject or '',statement.action.replace('_',' '),statement.object or '',statement.time or '',statement.modality])
        query+=' met meet meeting' if statement.action=='meeting' else ' unity government forming coalition' if statement.action=='coalition_proposal' else ''
        vector=self.model.encode([query],normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)[0];semantic=np.clip(self.vectors@vector,0,1);lexical=cosine_similarity(self.vectorizer.transform([query]),self.tfidf)[0];score=.8*semantic+.2*lexical
        indices=list(np.argsort(score)[::-1][:top_k]);original=statement.original_locator
        index=next((i for i,x in enumerate(self.candidates) if x['item']['meta']['article_id'] in statement.source_article_ids and x['index']==original['sentence_index']),None)
        if index is not None and index not in indices:indices.append(index)
        # Include top matching sentence per publisher to avoid a single long document monopolizing results.
        for article_id in {x['item']['meta']['article_id'] for x in self.candidates}:
            choices=[i for i,x in enumerate(self.candidates) if x['item']['meta']['article_id']==article_id]
            best=max(choices,key=lambda i:score[i])
            if best not in indices:indices.append(best)
        return [self.candidates[i]|{'semantic_similarity':float(semantic[i]),'tfidf_similarity':float(lexical[i])} for i in indices]
