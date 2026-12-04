"""Official RSS/Atom/list metadata with robots, domain and redirect checks."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo
import re
import time
import requests
from requests.adapters import HTTPAdapter
from lxml import etree, html
from tools.news_search import domain_allowed, canonical_url


def parse_date(value, timezone_name=None):
    if not isinstance(value, str):
        return None, None
    value = value.strip()
    try:
        if re.match(r'^\d{4}-\d{2}-\d{2}[T ]', value):
            date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        elif re.match(r'^\d{1,2}/[A-Za-z]+/\d{4}', value):
            date = datetime.strptime(value, '%d/%B/%Y %I:%M %p')
        else:
            date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            if not timezone_name:
                return None, 'timezone_missing'
            date = date.replace(tzinfo=ZoneInfo(timezone_name))
            basis = 'publisher_locale_configured_' + timezone_name
        else:
            basis = 'explicit_feed_offset'
        return date.astimezone(timezone.utc).isoformat(), basis
    except (TypeError, ValueError, OverflowError):
        return None, 'unparseable_no_relative_date_inference'


def parse_feed(data, source):
    tree = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True, recover=False))
    if etree.QName(tree).localname.lower() not in ('rss', 'feed', 'rdf'):
        raise ValueError('Not RSS/Atom')
    rows = []
    for item in tree.xpath('//*[local-name()="item" or local-name()="entry"]')[:150]:
        def texts(name):
            return ' '.join(item.xpath('./*[local-name()="' + name + '"]/text()')).strip()
        title = html.fromstring('<span>' + texts('title') + '</span>').text_content().strip()
        links = item.xpath('./*[local-name()="link" and (not(@rel) or @rel="alternate")]/@href')
        url = links[0] if links else texts('link')
        # Atom updated is not a publication date.
        published = texts('pubDate') or texts('published') or texts('date')
        parsed, tz = parse_date(published, source.get('timezone'))
        author = texts('creator') or texts('author')
        wire = next((agency for agency in ('Reuters', 'Associated Press', 'AFP', 'Anadolu', 'WAFA') if agency.lower() in author.lower()), None)
        description = None
        if source.get('rss_description_permission') == 'allowed':
            raw = texts('description') or texts('summary')
            if raw:
                description = ' '.join(html.fromstring('<div>' + raw + '</div>').text_content().split()[:35])
        if title and url:
            rows.append({'title': title, 'url': url, 'published_at': parsed, 'date_basis': 'official_feed_pubDate_or_published' if parsed else 'publication_unverified',
                         'timezone_basis': tz, 'date_verified': bool(parsed), 'description': description, 'wire_service': wire})
    return rows


def parse_public_list(data, page_url, source):
    tree = html.fromstring(data)
    rows = []
    pattern = source.get('article_url_pattern')
    if not pattern:
        return rows
    for a in tree.xpath('//a[@href]'):
        url = urljoin(page_url, a.get('href'))
        title = ' '.join(a.text_content().split())
        if not re.search(pattern, url) or not domain_allowed(url, source['domain']) or len(title) < 20:
            continue
        date, tz = None, None
        for ancestor in list(a.iterancestors())[:4]:
            text = ' '.join(ancestor.text_content().split())
            if len(text) > 1600:
                break
            dates = re.findall(r'\d{1,2}/[A-Za-z]+/\d{4}\s+\d{1,2}:\d{2}\s+[AP]M', text)
            article_urls = {canonical_url(urljoin(page_url, u)) for u in ancestor.xpath('.//a/@href') if re.search(pattern, urljoin(page_url, u))}
            if len(set(dates)) == 1 and article_urls == {canonical_url(url)}:
                date, tz = parse_date(dates[0], source.get('timezone'))
                break
        rows.append({'title': title, 'url': url, 'published_at': date, 'date_verified': bool(date),
                     'date_basis': 'official_list_article_card_date' if date else 'official_list_no_unique_date', 'timezone_basis': tz,
                     'description': None, 'wire_service': None})
    return rows


class OfficialCollector:
    def __init__(self):
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers['User-Agent'] = 'ProjectLLMResearch/0.3 (+local academic metadata experiment)'
        self.session.mount('https://', HTTPAdapter(max_retries=0))
        self.robots = {}
        self.audit = []

    def allowed(self, url):
        origin = f'{urlsplit(url).scheme}://{urlsplit(url).netloc}'
        if origin not in self.robots:
            try:
                r = self.session.get(origin + '/robots.txt', timeout=(5, 15), allow_redirects=False)
                parser = RobotFileParser()
                if r.status_code == 200:
                    parser.parse(r.text.splitlines())
                    self.robots[origin] = (parser, None)
                else:
                    self.robots[origin] = (None, r.status_code in (404, 410))
                self.audit.append({'url': origin + '/robots.txt', 'http_status': r.status_code, 'kind': 'robots'})
            except requests.RequestException as e:
                self.robots[origin] = (None, False)
                self.audit.append({'url': origin + '/robots.txt', 'error_type': type(e).__name__, 'kind': 'robots'})
        parser, fallback = self.robots[origin]
        return parser.can_fetch('ProjectLLMResearch/0.3', url) if parser else fallback

    def get(self, url, allowed_domains):
        started = time.perf_counter()
        current = url
        for _ in range(4):
            if not any(domain_allowed(current, d) for d in allowed_domains):
                return None, {'url': url, 'status': 'cross_domain_redirect_rejected'}
            if not self.allowed(current):
                return None, {'url': url, 'status': 'robots_disallowed_or_unverified'}
            try:
                with self.session.get(current, timeout=(5, 20), stream=True, allow_redirects=False) as r:
                    self.audit.append({'url': current, 'http_status': r.status_code, 'kind': 'metadata_endpoint'})
                    if r.status_code in (301, 302, 303, 307, 308):
                        current = urljoin(current, r.headers.get('Location', ''))
                        continue
                    if r.status_code != 200:
                        return None, {'url': url, 'status': f'http_{r.status_code}'}
                    chunks = bytearray()
                    for chunk in r.iter_content(32768):
                        chunks.extend(chunk)
                        if len(chunks) > 3000000:
                            return None, {'url': url, 'status': 'metadata_endpoint_size_limit'}
                    return bytes(chunks), {'url': url, 'final_url': current, 'status': 'ok', 'elapsed_seconds': round(time.perf_counter() - started, 3)}
            except requests.RequestException as e:
                return None, {'url': url, 'status': 'network_error', 'error_type': type(e).__name__}
        return None, {'url': url, 'status': 'redirect_limit'}

    def collect(self, source):
        all_rows, tests = [], []
        endpoints = source.get('feed_urls', [])
        if not endpoints:
            endpoints = [source['homepage']]
        for url in endpoints[:2]:
            data, status = self.get(url, source.get('endpoint_domains', [source['domain']]))
            tests.append(status)
            if data is None:
                continue
            try:
                rows = parse_feed(data, source)
                for row in rows:
                    row['collection_method'] = 'official_rss'
                all_rows.extend(rows)
            except (etree.XMLSyntaxError, ValueError):
                # Only official public lists, never article-body selectors.
                rows = parse_public_list(data, status['final_url'], source)
                for row in rows:
                    row['collection_method'] = 'official_public_list'
                all_rows.extend(rows)
                tree = html.fromstring(data)
                feeds = [urljoin(status['final_url'], x) for x in tree.xpath('//link[contains(@type,"rss") or contains(@type,"atom")]/@href')]
                for feed in feeds[:1]:
                    body, feed_status = self.get(feed, source.get('endpoint_domains', [source['domain']]))
                    tests.append(feed_status)
                    if body:
                        try:
                            for row in parse_feed(body, source):
                                row['collection_method'] = 'official_rss_autodiscovery'
                                all_rows.append(row)
                        except (etree.XMLSyntaxError, ValueError):
                            pass
        return {'source_id': source['source_id'], 'tests': tests, 'rows': all_rows}
