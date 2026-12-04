"""Offline tests for grounding, budgets, permissions, dates and unsafe redirects."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock

from lxml import html
from pydantic import ValidationError

from schemas.article import Article, EventConfig
from tools.news_search import candidates_from_record, canonical_url, classify_content, domain_allowed, search_media, relevance
from tools.article_extractor import ArticleExtractor, publication_metadata
from tools.news_collection import select_articles


def event():
    return EventConfig(event_id='test', event_name='Gaza ceasefire agreement', start_date='2025-01-15',
        end_date='2025-01-22', relevance_groups=[['gaza'], ['ceasefire'], ['deal']])


MEDIA = {'media_id': 'example', 'name': 'Example', 'country': 'Example', 'domain': 'example.com', 'role': 'perspective_analysis'}


def article(**changes):
    base = dict(article_id='one', event_id='test', media_id='example', media_name='Example', country='Example',
                title='Gaza ceasefire deal', url='https://example.com/news/1', search_query='test', source_role='perspective_analysis')
    base.update(changes)
    return Article(**base)


class CollectionTests(unittest.TestCase):
    def test_domain_spoofing_credentials_and_ip_rejected(self):
        for u in ['https://example.com.evil.test/news', 'https://example.com@evil.test/',
                  'file:///etc/passwd', 'https://127.0.0.1/a', 'https://example.com:8443/a']:
            self.assertFalse(domain_allowed(u, 'example.com'))
        self.assertTrue(domain_allowed('https://english.example.com/news', 'example.com'))

    def test_canonicalization_preserves_functional_query(self):
        self.assertEqual(canonical_url('https://EXAMPLE.com/news?id=12&utm_source=x#part'), 'https://example.com/news?id=12')

    def test_generated_url_without_search_evidence_is_never_candidate(self):
        record = {'search_query': 'q', 'url_citations': [{'url': 'https://example.com/news/1', 'title': 'Gaza ceasefire deal'}],
                  'action_sources': [], 'output_text': '{"articles":[{"url":"https://example.com/fabricated","title":"Fake"}]}'}
        result = candidates_from_record(record, MEDIA, event())
        self.assertEqual([a.url for a in result], ['https://example.com/news/1'])
        self.assertIsNone(result[0].published_at)

    def test_unverified_search_dates_do_not_become_publication_dates(self):
        record = {'search_query': 'q', 'url_citations': [{'url': 'https://example.com/news/1', 'title': 'Gaza ceasefire deal'}],
                  'output_text': '{"articles":[{"url":"https://example.com/news/1","published_at":"2025-01-15"}]}'}
        a = candidates_from_record(record, MEDIA, event())[0]
        self.assertEqual(a.search_reported_date, '2025-01-15')
        self.assertIsNone(a.published_at)

    def test_tracking_variants_are_one_candidate_and_maximum_two(self):
        record = {'search_query': 'q', 'url_citations': [{'url': u, 'title': 'Gaza ceasefire deal'} for u in [
            'https://example.com/a?utm_source=x', 'https://example.com/a', 'https://example.com/b', 'https://example.com/c']]}
        result = candidates_from_record(record, MEDIA, event())
        self.assertEqual(len(result), 2)
        self.assertEqual(len({a.url for a in result}), 2)

    def test_content_types_are_not_assumed_general_news(self):
        for url, kind in [('https://example.com/a.pdf', 'pdf'), ('https://example.com/', 'homepage'),
                          ('https://blogs.example.com/story', 'blog'), ('https://example.com/opinion/a', 'opinion'),
                          ('https://example.com/liveblog/a', 'liveblog')]:
            self.assertEqual(classify_content(url), kind)

    def test_missing_evidence_is_not_labeled_irrelevant(self):
        self.assertEqual(relevance('', event().relevance_groups)[0], 'unverified')

    def test_explicit_publication_date_not_modified_date(self):
        tree = html.fromstring('<html><meta property="article:published_time" content="2025-01-15T10:00:00Z"><meta property="article:modified_time" content="2026-11-29"></html>')
        date, status, *_ = publication_metadata(tree, 'https://example.com/a')
        self.assertTrue(date.startswith('2025-01-15'))
        self.assertEqual(status, 'verified')

    def test_missing_or_conflicting_dates_remain_unverified(self):
        tree = html.fromstring('<html><meta property="article:modified_time" content="2025-01-15"></html>')
        self.assertIsNone(publication_metadata(tree, 'https://example.com/2025/01/15/a')[0])
        tree = html.fromstring('<html><meta property="article:published_time" content="2025-01-15"><meta name="pubdate" content="2025-01-16"></html>')
        self.assertEqual(publication_metadata(tree, 'https://example.com/a')[1], 'conflicting')

    def test_unlicensed_body_rejected_by_schema(self):
        with self.assertRaises(ValidationError):
            article(body_text='This must not be persisted.')

    def test_reviewed_visible_article_date_ignores_sidebar_and_weather(self):
        tree = html.fromstring('<html><span class="weather-date">29/November/2026</span><span class="meta-itemin date">15/January/2025 09:43 PM</span><span class="meta-item date">29/November/2026 10:41 AM</span></html>')
        rules = [{'xpath': '//span[contains(concat(" ",normalize-space(@class)," ")," meta-itemin ") and contains(concat(" ",normalize-space(@class)," ")," date ")]', 'format': '%d/%B/%Y %I:%M %p'}]
        date, status, evidence, *_ = publication_metadata(tree, 'https://example.com/a', rules)
        self.assertEqual(date, '2025-01-15T21:43:00')
        self.assertEqual(status, 'verified')
        self.assertEqual(evidence[0]['timezone'], 'not_specified_by_page')

    def test_ambiguous_visible_selector_does_not_pick_first_date(self):
        tree = html.fromstring('<html><li class="date">January 15 2025 08:50:09</li><li class="date">January 17 2025 09:00:00</li></html>')
        rules = [{'xpath': '//li[@class="date"]', 'format': '%B %d %Y %H:%M:%S'}]
        self.assertIsNone(publication_metadata(tree, 'https://example.com/a', rules)[0])

    def test_missing_body_or_dates_cannot_be_selected(self):
        a = article(extraction_succeeded=True, word_count=300, content_type='news', relevance_status='keyword_match')
        self.assertEqual(select_articles([a], [MEDIA]), [])
        self.assertIn('publication_unverified', a.selection_reasons)

    def test_confirmed_news_selection_and_exact_body_duplicates(self):
        fields = dict(storage_permission='confirmed', storage_permission_basis='Synthetic test permission', body_text='Synthetic fixture',
                      body_stored=True, extraction_succeeded=True, extraction_status='success', date_status='in_range',
                      published_at='2025-01-15', content_type='news', relevance_status='keyword_match', body_sha256='identical')
        a = article(**fields)
        b = article(article_id='two', url='https://example.com/b', **fields)
        selected = select_articles([a, b], [MEDIA])
        self.assertEqual(len(selected), 1)
        self.assertEqual(b.duplicate_of, 'one')

    def test_failed_api_attempt_is_not_retried_on_notebook_rerun(self):
        client = MagicMock()
        client.responses.create.side_effect = RuntimeError('Synthetic network error')
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'search.json'
            first = search_media(client, MEDIA, event(), path)
            second = search_media(client, MEDIA, event(), path)
            self.assertEqual(first, second)
            self.assertEqual(client.responses.create.call_count, 1)

    def test_budget_exhausted_before_sixth_request(self):
        client = MagicMock()
        client.responses.create.side_effect = RuntimeError('Synthetic')
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'search.json'
            for i in range(5):
                search_media(client, {**MEDIA, 'media_id': str(i)}, event(), path)
            with self.assertRaises(RuntimeError):
                search_media(client, {**MEDIA, 'media_id': 'sixth'}, event(), path)
            self.assertEqual(client.responses.create.call_count, 5)

    def test_robots_forbidden_is_fail_closed(self):
        extractor = ArticleExtractor(event(), {})
        extractor._get = MagicMock(return_value=(None, {'status': 'http_403', 'http_status': 403}))
        self.assertFalse(extractor.robots_for('https://example.com/a', 'example.com')['allowed'])

    def test_cross_domain_redirect_not_followed(self):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = 302
        response.headers = {'Location': 'https://evil.test/a'}
        extractor = ArticleExtractor(event(), {}, session=session)
        raw, info = extractor._get('https://example.com/a', 'example.com')
        self.assertIsNone(raw)
        self.assertEqual(info['status'], 'redirect_domain_rejected')
        self.assertEqual(session.get.call_count, 1)

    def test_terms_prohibition_prevents_article_request(self):
        extractor = ArticleExtractor(event(), {})
        extractor.terms_for = MagicMock(return_value={'storage_permission': 'unconfirmed', 'automated_access': 'prohibited'})
        extractor.robots_for = MagicMock(return_value={'allowed': True})
        extractor._get = MagicMock()
        a = extractor.extract(article(), MEDIA)
        self.assertEqual(a.extraction_status, 'terms_prohibit_automation')
        extractor._get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
