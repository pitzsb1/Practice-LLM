"""Official REST requests. Key exists only in POST body, never in saved parameters."""
import requests


class NewsApiAiClient:
    terms_url='https://newsapi.ai/terms'
    def __init__(self,key): self.key=key
    def request(self,kind,params):
        endpoint={'usage':'usage','articles':'article/getArticles','events':'event/getEvents'}[kind]
        return requests.post('https://eventregistry.org/api/v1/'+endpoint,json=params|{'apiKey':self.key},timeout=(8,45),allow_redirects=False)
    @staticmethod
    def articles_params(start,end,count=100,page=1,keywords=None):
        return {'action':'getArticles','keyword':keywords or ['Gaza','Israel','Iran','Lebanon','Yemen','Palestine','Syria','Red Sea'],
            'keywordOper':'or','dateStart':start,'dateEnd':end,'lang':'eng','dataType':['news'],'isDuplicateFilter':'skipDuplicates',
            'articlesPage':page,'articlesCount':min(count,100),'articlesSortBy':'date','articlesSortByAsc':False,
            'articlesArticleBodyLen':-1,'includeSourceLocation':True,'includeArticleEventUri':True,'includeArticleAuthors':True,'resultType':'articles'}
