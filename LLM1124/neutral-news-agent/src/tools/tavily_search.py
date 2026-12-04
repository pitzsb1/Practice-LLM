"""Bounded Tavily REST transport. Only metadata is ever checkpointed."""
import json
import os
from pathlib import Path
import re
import time

import requests
from requests.adapters import HTTPAdapter

from tools.news_search import run_lock, save_json, utc_now


def sanitized(value):
    if isinstance(value, dict):
        forbidden = {'content', 'raw_content', 'body_text', 'article_body', 'html', 'api_key', 'authorization'}
        return {k: sanitized(v) for k, v in value.items() if k.lower() not in forbidden}
    if isinstance(value, list):
        return [sanitized(v) for v in value]
    if isinstance(value, str):
        for name in ('TAVILY_API_KEY', 'OPENAI_API_KEY'):
            key = os.environ.get(name)
            if key:
                value = value.replace(key, '[REDACTED]')
        return re.sub(r'(?:tvly|sk)-[A-Za-z0-9_-]{12,}', '[REDACTED]', value)
    return value


def safe_save(path, data):
    save_json(path, sanitized(data))


class TavilyRestClient:
    BASE = 'https://api.tavily.com'
    def __init__(self, api_key, session=None):
        if not api_key:
            raise ValueError('TAVILY_API_KEY required; key value is never logged.')
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'})
        self.session.mount('https://', HTTPAdapter(max_retries=0))

    def usage(self):
        try:
            with self.session.get(self.BASE + '/usage', timeout=(5, 30), allow_redirects=False) as r:
                if r.status_code != 200:
                    return {'http_status': r.status_code, 'success': False}
                data = r.json()
                result = {'http_status': 200, 'success': True, 'checked_at': utc_now()}
                for area in ('account', 'key'):
                    result[area] = {k: v for k, v in (data.get(area) or {}).items()
                        if k in ('usage', 'limit', 'current_plan', 'plan_usage', 'plan_limit', 'paygo_usage', 'paygo_limit',
                                 'search_usage', 'extract_usage', 'crawl_usage', 'map_usage', 'research_usage')}
                return result
        except (requests.RequestException, ValueError) as exc:
            return {'success': False, 'error_type': type(exc).__name__}

    def post_metadata(self, endpoint, payload, consumer):
        """consumer processes raw response in memory and returns metadata only."""
        started = time.perf_counter()
        try:
            with self.session.post(self.BASE + '/' + endpoint, json=payload, timeout=(5, 75), allow_redirects=False) as r:
                if r.status_code != 200:
                    return {'http_status': r.status_code, 'success': False,
                            'elapsed_seconds': round(time.perf_counter() - started, 3),
                            'error_type': 'HTTPError_NoResponseBodyLogged'}
                data = r.json()
                metadata = consumer(data)
                metadata.update(http_status=200, success=True, usage=data.get('usage'),
                                request_id=data.get('request_id'), provider_response_seconds=data.get('response_time'))
                return sanitized(metadata | {'elapsed_seconds': round(time.perf_counter() - started, 3)})
        except (requests.RequestException, ValueError) as exc:
            return {'success': False, 'error_type': type(exc).__name__, 'elapsed_seconds': round(time.perf_counter() - started, 3)}


class TavilyBudget:
    """Reserve before each attempt, never retry an attempted request after a rerun."""
    def __init__(self, ledger_path):
        self.path = Path(ledger_path)

    @staticmethod
    def free_guard(usage, reserve=7):
        account, key = usage.get('account', {}), usage.get('key', {})
        if not usage.get('success') or account.get('current_plan') != 'Researcher':
            return {'allowed': False, 'reason': 'free_researcher_quota_unverified'}
        limit, used = account.get('plan_limit'), account.get('plan_usage')
        if not isinstance(limit, (int, float)) or not isinstance(used, (int, float)):
            return {'allowed': False, 'reason': 'free_balance_unknown'}
        remaining = limit - used
        key_remaining = (key['limit'] - key.get('usage', 0)) if isinstance(key.get('limit'), (int, float)) else None
        return {'allowed': remaining >= reserve and (key_remaining is None or key_remaining >= reserve),
                'free_remaining': remaining, 'key_remaining': key_remaining, 'reserved_credits': reserve,
                'reason': 'free_quota_sufficient' if remaining >= reserve else 'free_quota_insufficient',
                'payments_or_recharge': False}

    def run(self, kind, identity, payload, action):
        if kind not in ('search', 'extract'):
            raise ValueError('Only Search and Extract are authorized')
        with run_lock(self.path.with_suffix('.lock')):
            state = json.loads(self.path.read_text()) if self.path.exists() else {'requests': []}
            old = next((r for r in state['requests'] if r['kind'] == kind and r['identity'] == identity), None)
            if old:
                if old['parameters'] != payload:
                    raise ValueError('Existing Tavily request parameters differ; no overwrite or retry.')
                return old
            searches = [r for r in state['requests'] if r['kind'] == 'search']
            extracts = [r for r in state['requests'] if r['kind'] == 'extract']
            if kind == 'search' and len(searches) >= 5:
                raise RuntimeError('Search request budget exhausted')
            if kind == 'extract':
                prior_urls = [u for r in extracts for u in r['parameters']['urls']]
                urls = payload['urls']
                if not urls or len(urls) != len(set(urls)) or len(extracts) >= 2 or len(prior_urls) + len(urls) > 5 or any(u in prior_urls for u in urls):
                    raise RuntimeError('Extract request/URL budget exhausted or duplicate URL')
            record = {'kind': kind, 'identity': identity, 'parameters': payload, 'status': 'started',
                      'attempted_at': utc_now(), 'response_metadata': None}
            state['requests'].append(record)
            safe_save(self.path, state)
            result = action()
            record.update(status='completed' if result.get('success') else 'failed', response_metadata=result)
            safe_save(self.path, state)
            return record


def search_parameters(event, media):
    return {'query': f'{event.event_name} agreement announcement implementation {event.start_date} {event.end_date}',
            'topic': 'news', 'search_depth': 'basic', 'auto_parameters': False,
            'include_domains': [media['domain']], 'include_domains_mode': 'restrict',
            'start_date': str(event.start_date), 'end_date': str(event.end_date), 'max_results': 3,
            'include_raw_content': True, 'include_answer': False, 'include_usage': True,
            'include_published_date': True, 'filter_by_published_date': False}


def search_once(client, budget, event, media, consumer):
    params = search_parameters(event, media)
    return budget.run('search', media['media_id'], params,
                      lambda: client.post_metadata('search', params, consumer))
