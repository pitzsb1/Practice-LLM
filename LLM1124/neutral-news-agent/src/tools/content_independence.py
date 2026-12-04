"""Transient body similarity and conservative origin groups, never proven independence."""
from collections import defaultdict
from difflib import SequenceMatcher
import re
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from agents.content_framing_analysis import sentences


def author_names(value):
    result=[]
    for item in value or []:
        if isinstance(item,str):result.append(item)
        elif isinstance(item,dict):
            name=item.get('name') or item.get('title') or item.get('label')
            if isinstance(name,dict):name=name.get('eng')
            if name:result.append(name)
    return result


def wire_origin(authors,text,url):
    author=' '.join(authors);edges=text[:600]+'\n'+text[-600:]
    for wire,pattern in [('Associated Press',r'\bAssociated Press\b|\bAP News\b'),('Reuters',r'\bReuters\b'),('AFP',r'\bAgence France.Presse\b|\bAFP\b'),('PA Media',r'\bPA Media\b|\bPress Association\b')]:
        if re.search(pattern,author,re.I):return wire,'author_metadata'
        if re.search(pattern,edges,re.I) and re.search(r'\b(?:copyright|all rights reserved|reporting by|written by|by\s+[A-Z])',edges,re.I):return wire,'credit_marker_with_wire_name_in_edge_text'
    if re.search(r'\(AP\)',text[:500]):return 'Associated Press','AP_dateline_marker'
    return None,'AP_URL_indicator_only' if '/ap_article/' in url else 'unconfirmed'


def analyze_independence(items,model):
    if not items:return [],[],np.zeros((0,0)),np.zeros((0,0))
    texts=[x['text'] for x in items]
    tfidf=cosine_similarity(TfidfVectorizer(stop_words='english',ngram_range=(1,2),sublinear_tf=True).fit_transform(texts))
    embeddings=[]
    for text in texts:
        words=text.split();chunks=[' '.join(words[i:i+110]) for i in range(0,len(words),110)] or ['']
        v=model.encode(chunks,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False);mean=v.mean(axis=0);embeddings.append(mean/(np.linalg.norm(mean) or 1))
    semantic=np.clip(np.asarray(embeddings)@np.asarray(embeddings).T,0,1)
    sentence_lists=[[' '.join(s.lower().split()) for _,_,s in sentences(t) if len(s.split())>=6] for t in texts]
    parents=list(range(len(items)))
    def find(i):
        while parents[i]!=i:i=parents[i]
        return i
    def union(i,j):parents[find(j)]=find(i)
    pairs=[]
    for i in range(len(items)):
        for j in range(i+1,len(items)):
            a,b=set(sentence_lists[i]),set(sentence_lists[j]);shared=len(a&b)/max(1,min(len(a),len(b)));order=SequenceMatcher(None,sentence_lists[i],sentence_lists[j],autojunk=False).ratio()
            probable=tfidf[i,j]>=.90 and shared>=.55
            if probable:union(i,j)
            pairs.append({'article_a':items[i]['meta']['article_id'],'article_b':items[j]['meta']['article_id'],'tfidf_similarity':float(tfidf[i,j]),'minilm_chunk_mean_similarity':float(semantic[i,j]),'shared_sentence_fraction_of_shorter':shared,'sentence_order_ratio':order,'probable_duplicate':bool(probable),'interpretation':'dependence_candidate_not_verified_independent_reporting'})
    groups=defaultdict(list)
    for i in range(len(items)):groups[find(i)].append(i)
    # Separate article-copy groups from conservative evidence-dependence groups.
    dependence=list(range(len(items)))
    def dfind(i):
        while dependence[i]!=i:i=dependence[i]
        return i
    def dunion(i,j):dependence[dfind(j)]=dfind(i)
    for pair in pairs:
        if pair['probable_duplicate']:
            i=next(k for k,x in enumerate(items) if x['meta']['article_id']==pair['article_a']);j=next(k for k,x in enumerate(items) if x['meta']['article_id']==pair['article_b']);dunion(i,j)
    wire_first={}
    for i,item in enumerate(items):
        wire,_=wire_origin(item.get('authors',[]),item['text'],item['meta']['url'])
        if wire:
            if wire in wire_first:dunion(i,wire_first[wire])
            else:wire_first[wire]=i
    results=[]
    for i,x in enumerate(items):
        m=x['meta'];wire,basis=wire_origin(x.get('authors',[]),x['text'],m['url']);members=groups[find(i)]
        status='syndicated_reporting' if wire else 'probable_duplicate' if len(members)>1 else 'independence_unknown'
        results.append({'article_id':m['article_id'],'source_name':m['media_name'],'source_country':m['source_country'],'authors':x.get('authors',[]),'wire_origin':wire,'wire_basis':basis,'independence_status':status,'dependence_group':'dependent_component:'+str(dfind(i)),'probable_duplicate_group':'similarity_group:'+str(find(i)),'duplicate_group_size':len(members),'independent_source_count':None,'independent_reporting_confirmed':False,'limitation':'Similarity suggests dependence; absence of wire credit never proves original reporting. Wire markers require editorial review.'})
    return results,pairs,tfidf,semantic
