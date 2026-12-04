"""Bounded official indexes and explicitly licensed release evidence."""
from datetime import datetime, timedelta
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
import requests

STATES = {'allowed', 'prohibited', 'unknown'}
PERMISSIONS = ('metadata_access_allowed', 'local_processing_allowed', 'external_llm_processing_allowed',
               'raw_storage_allowed', 'derived_output_allowed', 'local_display_allowed', 'public_display_allowed')
ACTORS = {'unifil', 'ocha', 'unrwa', 'houthi', 'hamas', 'hezbollah', 'uk', 'un', 'eu', 'netanyahu', 'eisenkot'}
PLACES = {'gaza', 'lebanon', 'iran', 'yemen', 'syria', 'israel', 'palestine', 'beirut', 'tehran'}
STOP = PLACES | ACTORS | set('with from after before amid says said into about over middle east news latest as the and for its this that more have'.split())


def registry(root):
    rows = json.loads((Path(root) / 'configs/source_registry.yaml').read_text())
    result = {}
    for row in rows:
        if row['source_id'] in result or any(row.get(key) not in STATES for key in PERMISSIONS):
            raise ValueError('invalid_source_registry')
        if urlsplit(row['policy_reference']).scheme != 'https' or '/' in row['official_domain']:
            raise ValueError('invalid_source_registry_url')
        result[row['source_id']] = row
    return result


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def facets(text):
    tokens = words(text)
    return {'actors': sorted(tokens & ACTORS), 'places': sorted(tokens & PLACES),
            'action_terms': sorted(w for w in tokens - STOP if len(w) > 3)}


def query_for(title, day, attempt=0):
    result = facets(title)
    anchors = result['places'] or result['actors']
    action = result['action_terms']
    chosen = anchors[:1] if attempt == 0 else anchors[1:2] or anchors[:1]
    if attempt:
        chosen += action[:2] if attempt == 1 else action[-2:]
    return {'text': ' '.join(chosen), 'date': day, 'round': attempt, **result}


def same_event(title, date, candidate):
    """Conservative match for external reports. Geography alone cannot match."""
    if not date or abs((date - candidate['date'].date()).days) > 1:
        return False
    original = facets(title)
    found = facets(candidate['title'])
    actions = set(original['action_terms']) & set(found['action_terms'])
    places = set(original['places']) & set(found['places'])
    actors = set(original['actors']) & set(found['actors'])
    return bool((places or actors) and len(actions) >= 3 and
                len(actions) / max(len(found['action_terms']), len(original['action_terms']), 1) >= .55)


class OfficialRetriever:
    def __init__(self, policies, now, session=None):
        self.policies = policies
        self.now = now
        self.session = session or requests.Session()
        self.audit = []
        self.cache = {}
        self.robots = {}

    def get(self, url, source, params=None, *, robots=True):
        policy = self.policies[source]
        if urlsplit(url).scheme != 'https' or urlsplit(url).netloc != policy['official_domain']:
            return None
        key = url, tuple(sorted((params or {}).items()))
        if key in self.cache:
            return self.cache[key]
        if robots:
            if source not in self.robots:
                response = self.get(f"https://{policy['official_domain']}/robots.txt", source, robots=False)
                parser = RobotFileParser()
                if response is not None:
                    parser.parse(response.text.splitlines())
                self.robots[source] = parser
            if not self.robots[source].can_fetch('NO-OTHER-LAND', url):
                self.audit.append({'source_id': source, 'status': 'robots_unavailable_or_disallowed', 'http_request': False})
                return None
        response = None
        status = 'request_error'
        try:
            result = self.session.get(url, params=params, timeout=(5, 10), allow_redirects=False,
                                      headers={'User-Agent': 'NO-OTHER-LAND/1.0 (local research)'})
            status = result.status_code
            if status == 200 and len(result.content) <= 2_000_000:
                response = result
        except requests.RequestException:
            pass
        self.audit.append({'source_id': source, 'status': status, 'http_request': True})
        self.cache[key] = response
        return response

    def search_gov(self, query):
        if not query:
            return []
        # Published official API, independent of crawling the public HTML site.
        response = self.get('https://www.gov.uk/api/search.json','govuk',
            {'q':query,'count':8,'order':'-public_timestamp','filter_organisations':'foreign-commonwealth-development-office',
             'fields':'title,link,public_timestamp,format'}, robots=False)
        if response is None:
            return []
        try:
            return [doc for item in response.json().get('results',[]) if (doc:=self.gov_candidate(item))]
        except (ValueError, AttributeError):
            return []

    def gov_candidate(self, item):
        if not isinstance(item,dict):
            return None
        link = item.get('link')
        title = item.get('title')
        if (not isinstance(title,str) or not title.strip() or not isinstance(link,str)
                or item.get('format')!='press_release' or not re.fullmatch(r'/government/news/[a-z0-9-]+',link)):
            return None
        try:
            date = datetime.fromisoformat(item['public_timestamp'].replace('Z','+00:00'))
            if not self.now-timedelta(days=7) <= date <= self.now:
                return None
        except (ValueError, TypeError, KeyError):
            return None
        return {'source_id':'govuk','title':title,'date':date,'url':'https://www.gov.uk'+link,
                'method':'official_search_api'}

    def listings(self):
        docs=[]
        for source, policy in self.policies.items():
            if policy['collection_method'] != 'official_listing' or policy['metadata_access_allowed']!='allowed':
                continue
            base=f"https://{policy['official_domain']}"
            response=self.get(base+policy['listing'],source)
            if response is None:
                continue
            for link in BeautifulSoup(response.text,'html.parser').select('a[href]'):
                url=urljoin(base,link['href'])
                title=' '.join(link.stripped_strings)
                if urlsplit(url).netloc != policy['official_domain'] or not urlsplit(url).path.startswith(policy['pattern']):
                    continue
                # Only use dates explicitly in listing labels or document URL, never the retrieval date.
                candidates=[title,url.replace('-',' ')]
                for label in candidates:
                    match=re.search(r'\b(\d{1,2}) (January|February|March|April|May|June|July|August|September|October|November|December) (20\d{2})\b',label,re.I)
                    if match:
                        try:
                            stamp=datetime.strptime(match[0],'%d %B %Y').replace(tzinfo=self.now.tzinfo)
                        except ValueError:
                            continue
                        if title and self.now-timedelta(days=7)<=stamp<=self.now:
                            docs.append({'source_id':source,'title':title,'date':stamp,'url':url,'method':'official_listing'})
                        break
        return list({doc['url']:doc for doc in docs}.values())

    def licensed_text(self, doc):
        if doc['source_id']!='govuk':
            return None
        path=urlsplit(doc['url']).path
        response=self.get('https://www.gov.uk/api/content'+path,'govuk',robots=False)
        if response is None:
            return None
        try:
            item=response.json()
            stamp=datetime.fromisoformat(item['first_published_at'].replace('Z','+00:00'))
            if not self.now-timedelta(days=7)<=stamp<=self.now or item.get('document_type')!='press_release':
                return None
            if item.get('base_path') != path or 'joint' in words(item.get('title','')):
                return None
            summary=unescape(item.get('description') or '').strip()
            body=BeautifulSoup(item['details']['body'],'html.parser')
            if any(term in body.get_text(' ',strip=True).casefold() for term in ('all rights reserved','third-party copyright','used with permission')):
                return None
            # Only the publisher's lead; no attributed quotations or raw article storage.
            lead=next((p.get_text(' ',strip=True) for p in body.select('p')
                       if len(p.get_text(' ',strip=True))>=65 and not p.find_parent('blockquote')), '')
            if not lead or len(lead)>500 or lead.endswith(':') or re.search(r'["“”]',lead):
                return None
            return stamp, summary, lead
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
