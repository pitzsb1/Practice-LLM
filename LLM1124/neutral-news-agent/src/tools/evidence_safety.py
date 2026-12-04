"""Phase-specific metadata-safe redaction without changing preserved V2 modules."""
import json,os,re,time
from pathlib import Path
import requests
from tools.tavily_search import TavilyRestClient

def sanitize(value):
    if isinstance(value,dict):return {k:sanitize(v)for k,v in value.items()if k.lower()not in('api_key','authorization','raw_content','body_text','html','content')}
    if isinstance(value,list):return [sanitize(v)for v in value]
    if isinstance(value,str):
        for name in('OPENAI_API_KEY','TAVILY_API_KEY'):
            key=os.environ.get(name)
            if key:value=value.replace(key,'[REDACTED]')
        return re.sub(r'(?<![A-Za-z0-9_])(?:sk|tvly)-[A-Za-z0-9_-]{12,}','[REDACTED]',value)
    return value

def safe_save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(sanitize(value),ensure_ascii=False,indent=2,default=str));temporary.replace(path)

class EvidenceSearchClient(TavilyRestClient):
    def post_metadata(self,endpoint,payload,consumer):
        started=time.perf_counter()
        try:
            with self.session.post(self.BASE+'/'+endpoint,json=payload,timeout=(5,75),allow_redirects=False)as r:
                if r.status_code!=200:return {'success':False,'http_status':r.status_code,'elapsed_seconds':round(time.perf_counter()-started,3)}
                data=r.json();metadata=consumer(data)
                return sanitize(metadata|{'success':True,'http_status':200,'usage':data.get('usage'),'elapsed_seconds':round(time.perf_counter()-started,3)})
        except(requests.RequestException,ValueError)as e:return {'success':False,'error_type':type(e).__name__,'elapsed_seconds':round(time.perf_counter()-started,3)}
