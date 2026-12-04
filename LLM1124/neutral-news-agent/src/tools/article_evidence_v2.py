"""Publisher-backed URL identity and metadata evidence; no article-body capture."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit

from lxml import html
import requests

from tools.article_extractor import ArticleExtractor
from tools.news_search import canonical_url, classify_content, domain_allowed, save_json, utc_now


def body_permissions_confirmed(policy):
    return all(policy.get(k) == 'confirmed' for k in
               ('body_access', 'transient_body_processing', 'external_body_transmission'))


def text_key(text):
    # Only Unicode/whitespace presentation differences; no fuzzy or semantic matching.
    import unicodedata
    return ' '.join(unicodedata.normalize('NFKC', text or '').split())


def iso_publication(value):
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}(?:$|[T ])', value):
        return None
    try:
        datetime.fromisoformat(value.replace('Z', '+00:00'))
        return value
    except ValueError:
        return None


def parse_head_metadata(head, url, domain):
    """Only title/link/date metadata. Never extract articleBody or visible article text."""
    tree = html.fromstring(head)
    canonicals, amp_links = [], []
    for node in tree.xpath('//link[@href]'):
        if 'canonical' in (node.get('rel') or '').lower().split():
            target = urljoin(url, node.get('href'))
            if domain_allowed(target, domain) and classify_content(target) not in ('homepage', 'pdf'):
                canonicals.append(canonical_url(target))
        if 'amphtml' in (node.get('rel') or '').lower().split():
            target = urljoin(url, node.get('href'))
            if domain_allowed(target, domain):
                amp_links.append(canonical_url(target))
    def meta(*labels):
        for node in tree.xpath('//meta[@content]'):
            label = (node.get('property') or node.get('name') or node.get('itemprop') or '').lower()
            if label in labels:
                return node.get('content')
        return None
    title = meta('og:title', 'twitter:title') or ' '.join(tree.xpath('//title/text()')) or None
    description = meta('og:description', 'description', 'twitter:description')
    # Retain only a short metadata excerpt, never an article paragraph or raw head.
    description = ' '.join(description.split()[:12]) if description else None
    publication_labels = ('article:published_time', 'datepublished', 'pubdate', 'publishdate', 'publication_date')
    publication_values = [n.get('content') for n in tree.xpath('//meta[@content]')
                          if (n.get('property') or n.get('name') or n.get('itemprop') or '').lower() in publication_labels]
    published = publication_values[0] if publication_values else None
    modified = meta('article:modified_time', 'datemodified', 'last-modified')
    source = 'html_meta'
    if not published:
        publication_values = re.findall(r'"datePublished"\s*:\s*"([^"<>]{1,60})"', head.decode('utf-8', errors='replace'))
        published = publication_values[0] if publication_values else None
        source = 'head_jsonld_datePublished' if publication_values else None
    if not modified:
        match = re.search(r'"dateModified"\s*:\s*"([^"<>]{1,60})"', head.decode('utf-8', errors='replace'))
        modified = match.group(1) if match else None
    unique = sorted(set(canonicals))
    publication_days = {datetime.fromisoformat(v.replace('Z', '+00:00')).date() for v in publication_values if iso_publication(v)}
    publication_conflict = len(publication_days) > 1
    if publication_conflict:
        published = None
    return {'title': title, 'description_excerpt': description,
            'publisher_canonical': unique[0] if len(unique) == 1 else None,
            'publisher_amphtml': amp_links[0] if len(set(amp_links)) == 1 else None,
            'canonical_conflict': len(unique) > 1, 'published_at': iso_publication(published),
            'publication_metadata_conflict': publication_conflict,
            'published_at_basis': source if iso_publication(published) else None,
            'modified_at': iso_publication(modified), 'head_sha256': hashlib.sha256(head).hexdigest()}


class EvidenceStore:
    def __init__(self, snapshots=None):
        self.snapshots = snapshots or []

    def add_previous(self, candidates):
        for row in candidates:
            if row.get('http_status') != 200 or not str(row.get('title_source', '')).startswith('page_metadata'):
                continue
            self.snapshots.append({'original_url': row['url'], 'normalized_url': canonical_url(row['url']),
                'final_url': row.get('final_url') or row['url'], 'title': row.get('title'),
                'description_excerpt': None, 'published_at': row.get('published_at') if row.get('date_status') == 'in_range' and row.get('publication_evidence') else None,
                'modified_at': None, 'status': 'verified_stage02_metadata', 'publisher_canonical': None,
                'canonical_conflict': False, 'redirects': [], 'media_id': row['media_id'],
                'observed_at': row.get('retrieved_at'), 'provenance': 'stage02_page_metadata',
                'publication_evidence': row.get('publication_evidence', []),
                'record_sha256': hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()})
            self.snapshots[-1]['event_relevance_status'] = row.get('relevance_status')
            self.snapshots[-1]['content_type'] = row.get('content_type')

    def identity(self, first, second, domain):
        a, b = canonical_url(first or ''), canonical_url(second or '')
        if not a or not b or not domain_allowed(a, domain) or not domain_allowed(b, domain):
            return {'same_article': False, 'basis': 'invalid_or_cross_domain', 'proof': []}
        if a == b:
            return {'same_article': True, 'basis': 'exact_url_after_tracking_cleanup', 'proof': []}
        graph = {}
        def edge(x, y, proof):
            x, y = canonical_url(x or ''), canonical_url(y or '')
            if x and y and domain_allowed(x, domain) and domain_allowed(y, domain):
                graph.setdefault(x, []).append((y, proof))
                graph.setdefault(y, []).append((x, proof))
        for s in self.snapshots:
            if s.get('canonical_conflict') or s.get('status') != 'metadata_observed':
                continue
            source, final = s['original_url'], s.get('final_url') or s['original_url']
            for redirect in s.get('redirects', []):
                edge(redirect['from'], redirect['to'], {'kind': 'publisher_http_redirect', **redirect})
            if s.get('publisher_canonical'):
                edge(final, s['publisher_canonical'], {'kind': 'publisher_rel_canonical', 'from': final,
                    'to': s['publisher_canonical'], 'head_sha256': s.get('head_sha256')})
            if s.get('publisher_amphtml'):
                edge(final, s['publisher_amphtml'], {'kind': 'publisher_rel_amphtml', 'from': final,
                    'to': s['publisher_amphtml'], 'head_sha256': s.get('head_sha256')})
        queue, seen = [(a, [])], {a}
        while queue:
            node, chain = queue.pop(0)
            for target, proof in graph.get(node, []):
                if target == b:
                    return {'same_article': True, 'basis': 'publisher_canonical_or_redirect', 'proof': chain + [proof]}
                if target not in seen:
                    seen.add(target)
                    queue.append((target, chain + [proof]))
        return {'same_article': False, 'basis': 'no_publisher_identity_proof', 'proof': []}

    def same_snapshots(self, url, media):
        return [s for s in self.snapshots if s.get('media_id') == media['media_id'] and
                s.get('status') in ('metadata_observed', 'verified_stage02_metadata') and
                self.identity(url, s['original_url'], media['domain'])['same_article']]

    def publication(self, url, media):
        rows = self.same_snapshots(url, media)
        if any(s.get('publication_metadata_conflict') for s in rows):
            return {'published_at': None, 'status': 'conflicting_publisher_dates', 'evidence': []}
        dates = [(s['published_at'], s['provenance']) for s in rows if iso_publication(s.get('published_at'))]
        days = {datetime.fromisoformat(v.replace('Z', '+00:00')).date() for v, _ in dates}
        if len(days) > 1:
            return {'published_at': None, 'status': 'conflicting_publisher_dates', 'evidence': dates}
        if dates:
            return {'published_at': dates[0][0], 'status': 'publisher_publication_verified', 'evidence': dates}
        return {'published_at': None, 'status': 'unverified', 'evidence': [],
                'modified_at': next((s.get('modified_at') for s in rows if s.get('modified_at')), None)}

    def excerpts(self, url, media):
        result = []
        for s in self.same_snapshots(url, media):
            for key, scope in [('title', 'publisher_headline'), ('description_excerpt', 'publisher_meta_description')]:
                if s.get(key):
                    result.append({'text': s[key], 'scope': scope, 'url': s['original_url'],
                                   'provenance': s['provenance'], 'record_sha256': s.get('head_sha256') or s.get('record_sha256')})
        return result

    def verify_statement(self, statement, quote, urls, selected_url, media):
        """Literal-source support only. A paraphrase/translation is not automatically entailed."""
        if not quote or not urls or len(quote.split()) > 12:
            return {'quote_located': False, 'source_statement_link_verified': False, 'reason': 'missing_or_oversized_quote'}
        if not all(self.identity(u, selected_url, media['domain'])['same_article'] for u in urls):
            return {'quote_located': False, 'source_statement_link_verified': False, 'reason': 'different_or_unproved_article'}
        q = text_key(quote)
        for excerpt in self.excerpts(selected_url, media):
            if q in text_key(excerpt['text']):
                literal = text_key(statement) == q
                return {'quote_located': True, 'source_statement_link_verified': literal,
                    'reason': 'literal_statement_in_publisher_metadata' if literal else 'quote_found_but_paraphrase_entailment_unverified',
                    'evidence_scope': excerpt['scope'], 'source_url': excerpt['url'],
                    'observed_excerpt': quote, 'source_record_sha256': excerpt['record_sha256'],
                    'independently_verified_fact': False}
        return {'quote_located': False, 'source_statement_link_verified': False,
                'reason': 'model_quote_not_found_in_independently_observed_metadata'}


class MetadataOnlyFetcher:
    def __init__(self, event, policies, cache_path):
        self.robot_client = ArticleExtractor(event, policies)
        self.event, self.cache_path = event, Path(cache_path)
        self.policies = policies.get('sources', {})
        self.cache = json.loads(self.cache_path.read_text()) if self.cache_path.exists() else []
        self.http_requests = []

    def fetch(self, url, media):
        previous = next((s for s in self.cache if s['original_url'] == url), None)
        if previous:
            return previous
        record = {'original_url': url, 'normalized_url': canonical_url(url), 'media_id': media['media_id'],
                  'status': 'started', 'observed_at': utc_now(), 'provenance': 'publisher_head_metadata',
                  'redirects': [], 'title': None, 'publisher_canonical': None,
                  'body_processed': False, 'body_transmitted_to_api': False, 'body_stored': False}
        self.cache.append(record)
        save_json(self.cache_path, self.cache)  # Failed or interrupted requests are not retried.
        started = time.perf_counter()
        if self.policies.get(media['media_id'], {}).get('automated_access') == 'prohibited':
            record['status'] = 'terms_prohibit_automation'
            save_json(self.cache_path, self.cache)
            return record
        current = url
        try:
            for _ in range(4):
                if not domain_allowed(current, media['domain']):
                    record['status'] = 'cross_domain_redirect_rejected'
                    break
                robot = self.robot_client.robots_for(current, media['domain'])
                record.setdefault('robots', []).append(robot)
                if not robot['allowed']:
                    record['status'] = 'robots_disallowed_or_unverified'
                    break
                delay = max(self.event.minimum_request_interval_seconds, robot.get('crawl_delay') or 0)
                if delay > 30:
                    record['status'] = 'crawl_delay_exceeds_budget'
                    break
                time.sleep(delay)
                with self.robot_client.session.get(current, timeout=(5, self.event.http_timeout_seconds),
                         stream=True, allow_redirects=False) as response:
                    record.update(http_status=response.status_code, final_url=current)
                    self.http_requests.append({'url': current, 'http_status': response.status_code})
                    if response.status_code in (301, 302, 303, 307, 308):
                        target = urljoin(current, response.headers.get('Location', ''))
                        if not response.headers.get('Location') or urlsplit(target).scheme != 'https':
                            record['status'] = 'unsafe_redirect'
                            break
                        record['redirects'].append({'from': current, 'to': target, 'http_status': response.status_code})
                        current = target
                        continue
                    if response.status_code != 200:
                        record['status'] = f'http_{response.status_code}'
                        break
                    if 'html' not in response.headers.get('Content-Type', '').lower():
                        record['status'] = 'non_html'
                        break
                    head = bytearray()
                    complete = False
                    for chunk in response.iter_content(1024):
                        combined = bytes(head) + chunk
                        end = combined.lower().find(b'</head>')
                        body = combined.lower().find(b'<body')
                        if end >= 0:
                            head = bytearray(combined[:end + 7])
                            complete = True
                            break
                        if body >= 0 or len(combined) > 131072:
                            break
                        head.extend(chunk)
                    if not complete:
                        record['status'] = 'head_boundary_not_confirmed'
                        break
                    record.update(parse_head_metadata(bytes(head), current, media['domain']))
                    if any(p in (record.get('title') or '').lower() for p in
                           ('access denied', 'just a moment', 'verify you are human', 'attention required', 'captcha')):
                        record.update(status='access_challenge', publisher_canonical=None)
                        break
                    header_canonical = response.links.get('canonical', {}).get('url')
                    if header_canonical:
                        header_canonical = canonical_url(urljoin(current, header_canonical))
                        if header_canonical and domain_allowed(header_canonical, media['domain']) and classify_content(header_canonical) != 'homepage':
                            if record.get('publisher_canonical') and record['publisher_canonical'] != header_canonical:
                                record.update(publisher_canonical=None, canonical_conflict=True)
                            else:
                                record['publisher_canonical'] = header_canonical
                    record['http_last_modified'] = response.headers.get('Last-Modified')
                    record['status'] = 'metadata_observed'
                    break
            else:
                record['status'] = 'redirect_limit'
        except requests.RequestException as exc:
            record.update(status='network_error', error_type=type(exc).__name__)
        except (ValueError, TypeError) as exc:
            record.update(status='metadata_parse_error', error_type=type(exc).__name__)
        record['elapsed_seconds'] = round(time.perf_counter() - started, 3)
        save_json(self.cache_path, self.cache)
        return record
