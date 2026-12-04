"""Synthetic unit fixtures only; never supplement actual collected data."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import json
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from schemas.news_article import NewsArticle
from tools.rss_collector import parse_feed,parse_date,parse_public_list
from tools.latest_news_collector import is_relevant,metadata_canonical,LatestNewsCollector,deduplicate


def article(**changes):
    data=dict(article_id='a',source_id='s',source_name='Synthetic Test Publisher',source_country='Test Country',source_type='test_fixture',
        title='Synthetic Gaza ceasefire test headline',url='https://example.com/a',canonical_url='https://example.com/a',
        published_at=datetime(2026,11,29,tzinfo=timezone.utc),collected_at=datetime(2026,11,30,tzinfo=timezone.utc),
        collection_method='synthetic_unit_fixture',date_verified=True,relevance_status='matched_topic_headline_not_fact_verified')
    return NewsArticle(**(data|changes))


class LatestCollectionTests(unittest.TestCase):
    def test_rss_publication_not_modified(self):
        xml=b'<rss><channel><item><title>Gaza news</title><link>https://example.com/a</link><pubDate>Sun, 29 Nov 2026 10:00:00 GMT</pubDate><description>DO_NOT_STORE</description></item></channel></rss>'
        row=parse_feed(xml,{})[0]
        self.assertTrue(row['date_verified']);self.assertIsNone(row['description'])
        self.assertEqual(row['published_at'],'2026-11-29T10:00:00+00:00')

    def test_atom_updated_never_used_as_publication(self):
        xml=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Gaza news</title><link href="https://example.com/a"/><updated>2026-11-29T10:00:00Z</updated></entry></feed>'
        row=parse_feed(xml,{})[0]
        self.assertFalse(row['date_verified']);self.assertIsNone(row['published_at'])

    def test_timezone_and_relative_dates(self):
        self.assertIsNone(parse_date('yesterday')[0])
        self.assertIsNone(parse_date('2026-11-29T10:00:00')[0])
        self.assertEqual(parse_date('29/November/2026 10:00 AM','Asia/Hebron')[0],'2026-11-29T08:00:00+00:00')

    def test_list_unique_article_date(self):
        data=b'<div><a href="/Pages/Details/1">Synthetic Gaza ceasefire headline</a><p>29/November/2026 10:00 AM</p></div>'
        rows=parse_public_list(data,'https://example.com/',{'domain':'example.com','article_url_pattern':r'/Pages/Details/\d+','timezone':'Asia/Hebron'})
        self.assertTrue(rows[0]['date_verified'])

    def test_ambiguous_list_date_not_attached(self):
        data=b'<div><a href="/Pages/Details/1">Synthetic Gaza ceasefire headline</a><a href="/Pages/Details/2">Other story</a><p>29/November/2026 10:00 AM</p></div>'
        rows=parse_public_list(data,'https://example.com/',{'domain':'example.com','article_url_pattern':r'/Pages/Details/\d+','timezone':'Asia/Hebron'})
        self.assertFalse(rows[0]['date_verified'])

    def test_permission_schema(self):
        with self.assertRaises(ValueError):article(description='Not authorized')
        self.assertEqual(article(description='Authorized short RSS description',storage_permission='allowed').storage_permission,'allowed')
        with self.assertRaises(ValueError):article(body_text='No full body schema')

    def test_tracking_not_functional_query_removal(self):
        self.assertEqual(metadata_canonical('https://example.com/a?id=1&traffic_source=rss&utm_source=x#f'),'https://example.com/a?id=1')
        self.assertIsNone(metadata_canonical('file:///private/data'))

    def test_topic_word_boundaries(self):
        settings={'topic_keywords':['Iran'],'conflict_keywords':['attack']}
        self.assertTrue(is_relevant('Iran attack reported',settings))
        self.assertFalse(is_relevant('Tirana attacks game records',settings))

    def test_dedup_preserves_different_publishers(self):
        self.assertEqual(len(deduplicate([article(),article()])),1)
        self.assertEqual(len(deduplicate([article(),article(article_id='b',source_id='t',url='https://other.example.com/a',canonical_url='https://other.example.com/a')])),2)

    def test_window_future_and_source_cap(self):
        with tempfile.TemporaryDirectory()as d:
            root=Path(d);(root/'configs').mkdir()
            config=json.loads((Path(__file__).resolve().parents[1]/'configs/media_sources_v2.json').read_text())
            config['sources']=[dict(config['sources'][0],source_id='s',domain='example.com')]
            (root/'configs/media_sources_v2.json').write_text(json.dumps(config))
            run=LatestNewsCollector(root,datetime(2026,11,30,tzinfo=timezone.utc))
            def row(i,date):return {'url':f'https://example.com/{i}','title':f'Synthetic Gaza attack report {i}','published_at':date,'date_verified':True,'collection_method':'official_rss'}
            rows=[row(i,'2026-11-29T00:00:00+00:00')for i in range(25)]+[row(99,'2026-12-01T00:00:00+00:00')]
            run.official=[{'source_id':'s','rows':rows,'tests':[]}];run.collect()
            self.assertEqual(len(run.articles),20)
            self.assertTrue(all(a.published_at<=run.as_of for a in run.articles))
