"""Polite bounded HTTP extraction; transient text is never a license grant."""
from datetime import datetime
import hashlib
import json
import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from lxml import html as lhtml
import requests
from requests.adapters import HTTPAdapter
import trafilatura

from schemas.article import word_count
from tools.news_search import canonical_url, classify_content, domain_allowed, relevance, utc_now


USER_AGENT = 'ProjectLLMResearch/0.2'


def publication_metadata(tree, page_url, visible_rules=None):
    """Accept explicit datePublished/publication tags, never URL or modified-time inference."""
    evidence = []
    for node in tree.xpath('//meta[@content]'):
        label = (node.get('property') or node.get('name') or node.get('itemprop') or '').lower()
        if label in ('article:published_time', 'datepublished', 'pubdate', 'publishdate', 'publication_date', 'date_published', 'parsely-pub-date'):
            evidence.append({'source': 'meta:' + label, 'value': node.get('content')})
    for node in tree.xpath('//time[@datetime]'):
        if 'datePublished' in (node.get('itemprop') or '') or 'publish' in (node.get('class') or '').lower():
            evidence.append({'source': 'time:published', 'value': node.get('datetime')})
    article_types = []
    json_authors = []
    def walk(value):
        if isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, dict):
            kind = value.get('@type', [])
            kind = [kind] if isinstance(kind, str) else kind
            if isinstance(kind, list) and any(t in ('NewsArticle', 'Article', 'BlogPosting', 'ReportageNewsArticle', 'LiveBlogPosting') for t in kind):
                node_url = value.get('url')
                if not node_url or not isinstance(node_url, str) or canonical_url(node_url) == canonical_url(page_url):
                    article_types.extend(kind)
                    if value.get('datePublished'):
                        evidence.append({'source': 'jsonld:datePublished', 'value': str(value['datePublished'])})
                    authors = value.get('author', [])
                    authors = authors if isinstance(authors, list) else [authors]
                    json_authors.extend(a.get('name', '') if isinstance(a, dict) else str(a) for a in authors)
            for key in ('@graph', 'mainEntity'):
                if key in value:
                    walk(value[key])
    for text in tree.xpath('//script[@type="application/ld+json"]/text()'):
        try:
            walk(json.loads(text))
        except (ValueError, TypeError):
            pass
    # Source-reviewed article-header selectors, never broad sidebar/footer date scans.
    for rule in visible_rules or []:
        nodes = tree.xpath(rule['xpath'])
        if len(nodes) != 1:
            continue
        displayed = ' '.join(' '.join(nodes[0].itertext()).split())
        if len(displayed) > 120:
            continue
        try:
            parsed = datetime.strptime(displayed, rule['format'])
            evidence.append({'source': 'visible_article_header', 'selector': rule['xpath'],
                             'displayed_value': displayed, 'value': parsed.isoformat(),
                             'timezone': 'not_specified_by_page'})
        except ValueError:
            evidence.append({'source': 'visible_article_header', 'selector': rule['xpath'], 'value': displayed})
    valid = []
    for e in evidence:
        try:
            raw = e['value'].strip()
            # ISO publication values only. Do not infer a date from ambiguous day/month text.
            if not re.match(r'^\d{4}-\d{2}-\d{2}(?:$|[T ])', raw):
                raise ValueError('not explicit ISO publication date')
            parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            e.update(normalized=parsed.isoformat() if len(raw) > 10 else parsed.date().isoformat(), valid=True)
            valid.append(e['normalized'])
        except (ValueError, TypeError, AttributeError):
            e['valid'] = False
    days = {datetime.fromisoformat(v).date() for v in valid}
    if len(days) > 1:
        return None, 'conflicting', evidence, article_types, json_authors
    return (valid[0] if valid else None), ('verified' if valid else 'unverified'), evidence, article_types, json_authors


class ArticleExtractor:
    def __init__(self, event, policies, session=None):
        self.event = event
        self.policies = policies.get('sources', {})
        self.session = session or requests.Session()
        self.session.trust_env = False  # no unrelated .netrc credentials or project proxy settings
        self.session.headers.update({'User-Agent': USER_AGENT, 'Accept': 'text/html,text/plain;q=0.9'})
        self.session.mount('https://', HTTPAdapter(max_retries=0))
        self.session.mount('http://', HTTPAdapter(max_retries=0))
        self.robots_cache = {}
        self.terms_cache = {}
        self.last_request = {}
        self.http_log = []

    def _get(self, url, domain, check_robots=False, limit=3_000_000):
        redirects = []
        robots_checks = []
        for _ in range(4):
            if not domain_allowed(url, domain):
                return None, {'status': 'redirect_domain_rejected', 'final_url': url, 'redirects': redirects, 'robots': robots_checks}
            if check_robots:
                check = self.robots_for(url, domain)
                robots_checks.append(check)
                if not check['allowed']:
                    return None, {'status': 'robots_disallowed_or_unverified', 'final_url': url, 'robots': robots_checks}
            host = urlsplit(url).hostname
            interval = self.event.minimum_request_interval_seconds
            if check_robots and robots_checks:
                interval = max(interval, robots_checks[-1].get('crawl_delay') or 0)
                if interval > 30:
                    return None, {'status': 'crawl_delay_exceeds_budget', 'final_url': url, 'robots': robots_checks}
            pause = interval - (time.monotonic() - self.last_request.get(host, 0))
            if pause > 0:
                time.sleep(pause)
            started = time.perf_counter()
            try:
                self.last_request[host] = time.monotonic()
                with self.session.get(url, timeout=(5, self.event.http_timeout_seconds), allow_redirects=False, stream=True) as response:
                    status = response.status_code
                    info = {'status': 'ok', 'http_status': status, 'final_url': url,
                            'content_type': response.headers.get('Content-Type', ''), 'redirects': list(redirects),
                            'robots': list(robots_checks)}
                    self.http_log.append({'url': url, 'http_status': status, 'elapsed_seconds': round(time.perf_counter() - started, 3)})
                    if status in (301, 302, 303, 307, 308):
                        target = urljoin(url, response.headers.get('Location', ''))
                        if not response.headers.get('Location') or (urlsplit(url).scheme == 'https' and urlsplit(target).scheme != 'https'):
                            info['status'] = 'unsafe_redirect'
                            return None, info
                        redirects.append({'from': url, 'to': target, 'http_status': status})
                        url = target
                        continue
                    if status != 200:
                        info['status'] = f'http_{status}'
                        return None, info
                    if not any(t in info['content_type'].lower() for t in ('text/html', 'text/plain', 'application/xhtml', 'text/')):
                        info['status'] = 'non_html_content'
                        return None, info
                    chunks, size = [], 0
                    for chunk in response.iter_content(65536):
                        size += len(chunk)
                        if size > limit:
                            info['status'] = 'response_size_limit'
                            return None, info
                        chunks.append(chunk)
                    return b''.join(chunks), info
            except requests.RequestException as exc:
                self.http_log.append({'url': url, 'error_type': type(exc).__name__, 'elapsed_seconds': round(time.perf_counter() - started, 3)})
                return None, {'status': 'network_error', 'error_type': type(exc).__name__, 'final_url': url, 'robots': robots_checks}
        return None, {'status': 'redirect_limit', 'final_url': url, 'redirects': redirects, 'robots': robots_checks}

    def robots_for(self, url, domain):
        origin = urlsplit(url)
        robots_url = f'{origin.scheme}://{origin.netloc}/robots.txt'
        if robots_url not in self.robots_cache:
            raw, info = self._get(robots_url, domain, limit=512_000)
            parser = None
            status = info['status']
            if raw is not None:
                text = raw.decode('utf-8', errors='replace')
                if '<html' in text[:500].lower() or not re.search(r'^\s*(user-agent|sitemap|disallow|allow)\s*:', text, re.M | re.I):
                    status = 'invalid_robots_response'
                else:
                    parser = RobotFileParser(robots_url)
                    parser.parse(text.splitlines())
            self.robots_cache[robots_url] = (parser, info, status)
        parser, info, status = self.robots_cache[robots_url]
        allowed = parser.can_fetch(USER_AGENT, url) if parser else info.get('http_status') in (404, 410)
        return {'url': robots_url, 'checked_at': utc_now(), 'http_status': info.get('http_status'),
                'status': status, 'user_agent': USER_AGENT, 'target_url': url, 'allowed': allowed,
                'crawl_delay': (parser.crawl_delay(USER_AGENT) or parser.crawl_delay('*')) if parser else None}

    def terms_for(self, media):
        mid, domain = media['media_id'], media['domain']
        if mid in self.terms_cache:
            return self.terms_cache[mid]
        policy = self.policies.get(mid, {})
        result = {'checked_at': utc_now(), 'terms_url': policy.get('terms_url'),
                  'review_note': policy.get('review_note'), 'storage_permission': policy.get('storage_permission', 'unconfirmed'),
                  'storage_permission_basis': policy.get('storage_permission_basis'),
                  'automated_access': policy.get('automated_access', 'unconfirmed'), 'status': 'unconfirmed', 'checks': []}
        target = policy.get('terms_url')
        raw = None
        if not target:
            homepage = policy.get('homepage') or f'https://{domain}/'
            raw, info = self._get(homepage, domain, check_robots=True)
            result['checks'].append({'kind': 'homepage', **info})
            if raw:
                try:
                    tree = lhtml.fromstring(raw)
                    links = tree.xpath('//a[@href]')
                    for a in links:
                        label = (' '.join(a.itertext()) + ' ' + a.get('href', '')).lower()
                        if re.search(r'terms|conditions|copyright|kullan.m', label):
                            link = urljoin(info['final_url'], a.get('href'))
                            if domain_allowed(link, domain):
                                target = link
                                result['terms_url'] = link
                                break
                except (ValueError, TypeError):
                    pass
            raw = None
        if target:
            raw, info = self._get(target, domain, check_robots=True)
            result['checks'].append({'kind': 'terms', **info})
            if raw:
                try:
                    text = ' '.join(lhtml.fromstring(raw).itertext())
                    # Restrictions only; never infer permission from absence of a ban.
                    prohibition = re.search(r'(?:may not|must not|prohibit\w*|not permitted|not allowed)[^.]{0,220}(?:scrap\w*|crawl\w*|automated|robots)|(?:scrap\w*|crawl\w*|automated|robots)[^.]{0,220}(?:prohibit\w*|not permitted|not allowed)', text, re.I)
                    result.update(status='retrieved_reviewed_metadata_only', terms_sha256=hashlib.sha256(raw).hexdigest())
                    if prohibition:
                        result['automated_access'] = 'prohibited'
                        result['restriction_detected'] = True
                except (ValueError, TypeError):
                    result['status'] = 'terms_parse_failed'
            else:
                result['status'] = 'terms_inaccessible'
        else:
            result['status'] = 'no_terms_link_verified'
        if result['storage_permission'] != 'confirmed' or not result['storage_permission_basis']:
            result['storage_permission'] = 'unconfirmed'
        self.terms_cache[mid] = result
        return result

    def extract(self, article, media):
        a = article.model_copy(deep=True)
        a.terms = self.terms_for(media)
        a.storage_permission = a.terms['storage_permission']
        a.storage_permission_basis = a.terms.get('storage_permission_basis')
        a.robots = [self.robots_for(a.url, media['domain'])]
        if a.content_type in ('pdf', 'homepage', 'liveblog', 'blog', 'opinion', 'column', 'analysis', 'video'):
            a.extraction_status = 'excluded_content_type'
            a.error_message = f'Non-general-news content: {a.content_type}'
            return a
        if a.terms['automated_access'] == 'prohibited':
            a.extraction_status = 'terms_prohibit_automation'
            a.error_message = 'Automated access prohibition detected; no article request sent.'
            return a
        raw, info = self._get(a.url, media['domain'], check_robots=True)
        a.http_status = info.get('http_status')
        a.final_url = info.get('final_url')
        a.robots = info.get('robots') or a.robots
        if raw is None:
            a.extraction_status = info['status']
            a.error_message = info['status'] + (':' + info['error_type'] if info.get('error_type') else '')
            return a
        a.retrieved_at = utc_now()
        try:
            tree = lhtml.fromstring(raw)
            visible_rules = self.policies.get(media['media_id'], {}).get('publication_date_rules', [])
            published, date_status, evidence, types, authors = publication_metadata(tree, info['final_url'], visible_rules)
            a.publication_evidence = evidence
            a.published_at = published
            a.date_status = date_status
            if published:
                day = datetime.fromisoformat(published).date()
                a.date_status = 'in_range' if self.event.start_date <= day <= self.event.end_date else 'out_of_range'
            document = trafilatura.bare_extraction(raw, url=info['final_url'], with_metadata=True,
                include_comments=False, include_tables=False, favor_precision=True,
                date_extraction_params={'extensive_search': False, 'original_date': True})
            if document is None:
                a.extraction_status = 'extraction_failed'
                a.error_message = 'trafilatura returned no article content.'
                return a
            if document.title:
                a.title, a.title_source = document.title, 'page_metadata:trafilatura'
            a.author = document.author or (', '.join(authors) if authors else None)
            sections = tree.xpath('//meta[@property="article:section"]/@content')
            detected = classify_content(info['final_url'], a.title, ' '.join(sections))
            if 'LiveBlogPosting' in types:
                detected = 'liveblog'
            elif 'BlogPosting' in types:
                detected = 'blog'
            elif detected == 'unknown' and (types or tree.xpath('//article') or tree.xpath('//meta[@property="og:type" and @content="article"]')
                    or (document.title and any(e.get('source') == 'visible_article_header' and e.get('valid') for e in evidence))):
                detected = 'news'
            a.content_type = detected
            a.content_type_evidence = types + sections + (['reviewed_article_header_heuristic']
                if any(e.get('source') == 'visible_article_header' and e.get('valid') for e in evidence) else [])
            text = document.text or ''
            description = document.description or ''
            a.relevance_status, a.relevance_matches = relevance(' '.join([a.title or '', description, text]), self.event.relevance_groups)
            a.relevance_basis = 'page_title_description_and_transient_body_keyword_rules'
            a.word_count = word_count(text)
            a.extraction_attempted = True
            a.body_sha256 = hashlib.sha256(text.encode('utf-8')).hexdigest() if text else None
            agency = re.search(r'\b(Reuters|Associated Press|AFP|Anadolu|AP)\b', a.author or '', re.I)
            dateline = re.search(r'^[^\n]{0,150}\((Reuters|AP|AFP)\)', text[:400], re.I)
            match = agency or dateline
            if match:
                a.syndication_status, a.syndication_agency = 'detected', match.group(1)
                a.syndication_evidence = 'author_credit' if agency else 'opening_dateline'
            elif a.author:
                a.syndication_status = 'not_detected_in_available_credit'
            a.warnings.append('No detected wire credit does not establish source independence.')
            paywall = bool(re.search(r'"isAccessibleForFree"\s*:\s*(?:false|"false")', raw.decode('utf-8', errors='replace'), re.I))
            title_lower = (a.title or '').lower()
            if any(x in title_lower for x in ('access denied', 'just a moment', 'verify you are human', 'attention required')):
                a.extraction_status = 'access_challenge'
                a.error_message = 'Access challenge page; no bypass attempted.'
            elif paywall:
                a.extraction_status = 'paywall_detected'
                a.error_message = 'Paywall metadata detected; no bypass attempted.'
            elif not text.strip() or a.word_count < self.event.min_body_words:
                a.extraction_status = 'insufficient_body'
                a.error_message = f'Extracted text below {self.event.min_body_words}-word minimum; not assumed complete.'
            else:
                a.extraction_succeeded = True
                if a.storage_permission == 'confirmed' and a.storage_permission_basis:
                    a.body_text = text
                    a.body_stored = True
                    a.extraction_status = 'success'
                else:
                    a.extraction_status = 'extracted_not_stored_permission_unconfirmed'
                    a.error_message = 'Body processed transiently, not persisted: applicable storage permission unconfirmed.'
            # raw HTML and text are discarded on return; no fallback to generated search summaries.
        except Exception as exc:
            a.extraction_status = 'metadata_or_extraction_error'
            a.error_message = type(exc).__name__
        return a
