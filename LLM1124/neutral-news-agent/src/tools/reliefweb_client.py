"""Disabled until an approved appname and content terms are confirmed."""
def reports_payload(query,start,end,country_iso3=None):
    conditions=[{'field':'date.original','value':{'from':start,'to':end}}]
    if country_iso3:conditions.append({'field':'country.iso3','value':country_iso3})
    return {'query':{'value':query,'operator':'AND'},'filter':{'operator':'AND','conditions':conditions},'limit':5,
        'profile':'list','fields':{'include':['title','url','date.original','source.name','source.homepage','origin']}}

class ReliefWebClient:
    def __init__(self,appname=None,approved=False,terms_confirmed=False):
        self.appname=appname;self.enabled=bool(appname and approved and terms_confirmed)
    def search(self,payload,budget,consumer):
        if not self.enabled:return {'status':'disabled','reason':'preapproved_appname_or_reuse_terms_not_confirmed','api_calls':0}
        import requests,hashlib,json
        def action():
            session=requests.Session();session.trust_env=False
            try:
                response=session.post('https://api.reliefweb.int/v2/reports',params={'appname':self.appname},json=payload,timeout=(5,25),allow_redirects=False)
                if response.status_code!=200:return {'success':False,'http_status':response.status_code}
                return consumer(response.json())|{'success':True}
            except requests.RequestException as e:return {'success':False,'error_type':type(e).__name__}
        return budget.run('reliefweb',hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest(),payload,action)
