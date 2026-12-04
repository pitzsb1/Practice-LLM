"""Extraction only for insufficient-text, eligible, non-blocked URLs."""
import hashlib
import json

from tools.news_search import canonical_url, domain_allowed


def plan_extract(candidates, known_blocked_urls, store, media_by_id):
    selected, excluded = [], []
    for c in candidates:
        media = media_by_id[c['media_id']]
        reasons = []
        if c.get('raw_content_exists') and c.get('text_quality_pass'):
            reasons.append('search_already_returned_sufficient_text')
        if not c.get('domain_match') or not domain_allowed(c['url'], media['domain']):
            reasons.append('domain_mismatch')
        if not c.get('date_in_range'):
            reasons.append('date_missing_out_of_range_or_unverified_period')
        if not c.get('relevance_verified') or c.get('article_type') != 'news':
            reasons.append('event_or_article_type_ineligible')
        if c.get('access_blocked') or c.get('paywall_or_challenge'):
            reasons.append('access_restriction_no_bypass')
        if any(store.identity(c['url'], u, media['domain'])['same_article'] for u in known_blocked_urls):
            reasons.append('previous_explicit_http403_or_robots_restriction')
        if reasons:
            excluded.append({'url': c['url'], 'media_id': c['media_id'], 'reasons': reasons})
        elif len(selected) < 5 and canonical_url(c['url']) not in {canonical_url(u) for u in selected}:
            selected.append(c['url'])
    return selected, excluded


def extract_once(client, budget, urls, consumer):
    if not urls or len(urls) > 5:
        raise ValueError('Extract requires one to five eligible URLs')
    params = {'urls': urls, 'extract_depth': 'basic', 'format': 'text',
              'include_images': False, 'include_published_date': True, 'include_usage': True}
    identity = hashlib.sha256(json.dumps(urls, sort_keys=True).encode()).hexdigest()[:20]
    return budget.run('extract', identity, params, lambda: client.post_metadata('extract', params, consumer))
