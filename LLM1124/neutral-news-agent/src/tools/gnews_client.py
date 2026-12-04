"""Official GNews header authentication, hard request timeout, no retry adapters."""
import requests
import time


class GNewsClient:
    terms_url='https://gnews.io/legal/terms-of-service'
    def __init__(self,key): self.key=key; self.last_finished=None
    def request(self,kind,params):
        if kind!='articles': raise ValueError('No documented account endpoint used')
        if self.last_finished is not None:
            time.sleep(max(0,1.1-(time.monotonic()-self.last_finished)))
        try:
            return requests.get('https://gnews.io/api/v4/search',params=params,headers={'X-Api-Key':self.key},timeout=(8,45),allow_redirects=False)
        finally:
            self.last_finished=time.monotonic()
