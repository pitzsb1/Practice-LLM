"""Offline publisher identity and literal-source checks, not synthetic live evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

from schemas.article import EventConfig
from schemas.article_analysis_v2 import AnalysisOutputV2
from tools.article_evidence_v2 import (EvidenceStore, MetadataOnlyFetcher, body_permissions_confirmed,
                                     iso_publication, parse_head_metadata)
from tools.news_search import canonical_url
from agents.article_analysis_v2 import AnalysisExperimentV2, empty_output, validate_v2


URL = 'https://example.com/gaza-ceasefire-agreement'
AMP = 'https://example.com/amp/gaza-ceasefire-agreement'
MEDIA = {'media_id': 'sample', 'name': 'Sample', 'country': 'Sample', 'domain': 'example.com'}


def snapshot(url=URL, canonical=None):
    return {'original_url': url, 'final_url': url, 'media_id': 'sample', 'status': 'metadata_observed',
        'publisher_canonical': canonical, 'canonical_conflict': False, 'redirects': [],
        'title': 'Gaza ceasefire agreement', 'published_at': '2025-01-15', 'modified_at': '2026-11-29',
        'provenance': 'publisher_head_metadata', 'head_sha256': 'synthetic_fixture', 'description_excerpt': None}


def event():
    return EventConfig(event_id='test', event_name='Gaza ceasefire agreement', start_date='2025-01-15', end_date='2025-01-22',
                       relevance_groups=[['gaza'], ['ceasefire'], ['agreement']], minimum_request_interval_seconds=0)


def output():
    d = empty_output().model_dump()
    d.update(title='Gaza ceasefire agreement', url=URL, published_at='2025-01-15', content_type='news',
        fact_candidates=[{'statement': 'Gaza ceasefire agreement', 'statement_ko': '가자 휴전 합의',
            'attributed_to': None, 'evidence_urls': [URL], 'support_quote': 'Gaza ceasefire agreement',
            'evidence_description': 'headline_only', 'evidence_status': 'unverified'}])
    return AnalysisOutputV2.model_validate(d)


def record():
    return {'response_status': 'completed', 'action_sources': [{'url': URL}], 'url_citations': [],
            'web_search_calls': [{'status': 'completed', 'action': {'type': 'search'}}]}


def experiment_fixture(root, reusable=False):
    for d in ['configs', 'prompts', 'data/raw/middle_east/test', 'data/processed/test', 'outputs/logs']:
        (root / d).mkdir(parents=True, exist_ok=True)
    sources = [{**MEDIA, 'media_id': str(i), 'enabled': True, 'role': 'perspective_analysis'} for i in range(5)]
    (root / 'configs/collection_event.json').write_text(event().model_dump_json())
    (root / 'configs/media_sources.json').write_text(json.dumps({'sources': sources}))
    (root / 'configs/collection_policy.json').write_text('{"sources": {}}')
    (root / 'prompts/article_analysis_v2.txt').write_text('Synthetic fixture prompt')
    v1, candidates, records = [], [], []
    for s in sources:
        value = output().model_dump() if reusable else empty_output().model_dump()
        for group in ['fact_candidates', 'claims', 'interpretations']:
            for item in value[group]:
                item['evidence_description'] = '"Gaza ceasefire agreement"'
        value.update(media_id=s['media_id'], media_name=s['name'], analysis_status='partial' if reusable else 'insufficient_evidence',
                     validation={'url_grounded': reusable, 'date_status': 'verified_stage02_page_publication_metadata' if reusable else 'unverified', 'issues': []})
        v1.append(value)
        records.append({**record(), 'media_id': s['media_id'], 'media_name': s['name'], 'model_output': None})
        candidates.append({'url': URL, 'media_id': s['media_id'], 'title': 'Gaza ceasefire agreement',
            'http_status': 200, 'title_source': 'page_metadata:synthetic_fixture', 'published_at': '2025-01-15',
            'date_status': 'in_range', 'publication_evidence': [{'source': 'fixture_publication'}],
            'relevance_status': 'keyword_match', 'content_type': 'news', 'extraction_status': 'success',
            'body_text': 'DO_NOT_TRANSMIT_THIS_BODY'})
    (root / 'data/processed/test/article_analyses.json').write_text(json.dumps(v1))
    (root / 'data/raw/middle_east/test/article_candidates.json').write_text(json.dumps(candidates))
    (root / 'outputs/logs/article_analysis_test.json').write_text(json.dumps({'records': records}))
    return AnalysisExperimentV2(root)


class FakeClient:
    max_retries = 0
    def __init__(self):
        self.calls = []
        self.responses = SimpleNamespace(create=self.create)
    def create(self, **kwargs):
        self.calls.append(kwargs)
        payload = {'output': [{'type': 'web_search_call', 'status': 'completed', 'action': {
            'type': 'search', 'sources': [{'url': URL}]}}], 'usage': {'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2}}
        return SimpleNamespace(status='completed', model='synthetic', output_text=output().model_dump_json(),
                               model_dump=lambda **kwargs: payload)


class EvidenceV2Tests(TestCase):
    def test_amp_syntax_alone_is_not_identity(self):
        self.assertFalse(EvidenceStore().identity(URL, AMP, 'example.com')['same_article'])

    def test_actual_hurriyet_failure_has_no_offline_canonical_proof(self):
        root = Path(__file__).resolve().parents[1]
        log = json.loads((root / 'outputs/logs/article_analysis_gaza_ceasefire_202501.json').read_text())
        row = next(r for r in log['records'] if r['media_name'] == 'Hürriyet Daily News')
        original = row['model_output']['url']
        amp = next(s['url'] for s in row['action_sources'] if '/amp/' in s['url'] and '204820' in s['url'])
        self.assertFalse(EvidenceStore().identity(original, amp, 'hurriyetdailynews.com')['same_article'])

    def test_publisher_canonical_proves_amp_identity(self):
        store = EvidenceStore([snapshot(AMP, URL)])
        proof = store.identity(URL, AMP, 'example.com')
        self.assertTrue(proof['same_article'])
        self.assertEqual(proof['proof'][0]['kind'], 'publisher_rel_canonical')

    def test_http_redirect_is_a_publisher_proof(self):
        s = snapshot(AMP)
        s['redirects'] = [{'from': AMP, 'to': URL, 'http_status': 301}]
        self.assertTrue(EvidenceStore([s]).identity(AMP, URL, 'example.com')['same_article'])

    def test_similar_story_ids_do_not_share_dates(self):
        store = EvidenceStore([snapshot('https://example.com/story-204811')])
        self.assertIsNone(store.publication('https://example.com/story-204820', MEDIA)['published_at'])

    def test_date_reuse_requires_same_article(self):
        store = EvidenceStore([snapshot(AMP, URL)])
        self.assertEqual(store.publication(URL, MEDIA)['published_at'], '2025-01-15')
        self.assertIsNone(EvidenceStore([snapshot(AMP)]).publication(URL, MEDIA)['published_at'])

    def test_canonical_to_other_domain_or_homepage_is_ignored(self):
        for target in ('https://evil.test/article', 'https://example.com/'):
            meta = parse_head_metadata(f'<html><head><link rel="canonical" href="{target}"></head></html>'.encode(), AMP, 'example.com')
            self.assertIsNone(meta['publisher_canonical'])

    def test_conflicting_canonical_does_not_merge(self):
        s = snapshot(AMP, URL)
        s['canonical_conflict'] = True
        self.assertFalse(EvidenceStore([s]).identity(AMP, URL, 'example.com')['same_article'])

    def test_tracking_cleanup_preserves_original_and_functional_id(self):
        original = 'https://example.com/a?id=123&utm_source=x#fragment'
        self.assertEqual(canonical_url(original), 'https://example.com/a?id=123')
        self.assertIn('utm_source', original)

    def test_modified_is_not_published(self):
        m = parse_head_metadata(b'<html><head><meta property="article:modified_time" content="2025-01-15"></head></html>', URL, 'example.com')
        self.assertIsNone(m['published_at'])
        self.assertEqual(m['modified_at'], '2025-01-15')

    def test_conflicting_publication_fields_in_one_head_are_not_selected(self):
        raw = b'<html><head><meta property="article:published_time" content="2025-01-15"><meta name="pubdate" content="2025-01-17"></head></html>'
        meta = parse_head_metadata(raw, URL, 'example.com')
        self.assertIsNone(meta['published_at'])
        self.assertTrue(meta['publication_metadata_conflict'])

    def test_relative_dates_are_rejected(self):
        self.assertIsNone(iso_publication('1.9 years ago'))
        self.assertIsNone(iso_publication('January 15, 2025'))

    def test_conflicting_publication_dates_remain_unverified(self):
        a, b = snapshot(), snapshot()
        b['published_at'] = '2025-01-16'
        p = EvidenceStore([a, b]).publication(URL, MEDIA)
        self.assertEqual(p['status'], 'conflicting_publisher_dates')
        self.assertIsNone(p['published_at'])

    def test_generated_quote_without_observed_source_is_not_evidence(self):
        proof = EvidenceStore().verify_statement('Gaza ceasefire agreement', 'Gaza ceasefire agreement', [URL], URL, MEDIA)
        self.assertFalse(proof['source_statement_link_verified'])

    def test_real_quote_alone_does_not_entail_a_paraphrase(self):
        proof = EvidenceStore([snapshot()]).verify_statement('가자 협정이 실제 이행되었다.', 'Gaza ceasefire agreement', [URL], URL, MEDIA)
        self.assertTrue(proof['quote_located'])
        self.assertFalse(proof['source_statement_link_verified'])

    def test_literal_statement_matches_observed_metadata_but_not_world_truth(self):
        proof = EvidenceStore([snapshot()]).verify_statement('Gaza ceasefire agreement', 'Gaza ceasefire agreement', [URL], URL, MEDIA)
        self.assertTrue(proof['source_statement_link_verified'])
        self.assertFalse(proof['independently_verified_fact'])
        self.assertEqual(proof['evidence_scope'], 'publisher_headline')

    def test_body_gate_needs_all_three_permissions(self):
        self.assertFalse(body_permissions_confirmed({'body_access': 'confirmed'}))
        self.assertFalse(body_permissions_confirmed({'body_access': 'confirmed', 'transient_body_processing': 'confirmed'}))
        self.assertTrue(body_permissions_confirmed(dict.fromkeys(['body_access', 'transient_body_processing', 'external_body_transmission'], 'confirmed')))

    def test_head_only_fetch_does_not_store_article_body_and_is_cached(self):
        with TemporaryDirectory() as tmp:
            fetcher = MetadataOnlyFetcher(event(), {}, Path(tmp) / 'metadata.json')
            fetcher.robot_client.robots_for = MagicMock(return_value={'allowed': True})
            response = MagicMock()
            response.status_code = 200
            response.headers = {'Content-Type': 'text/html'}
            response.links = {}
            response.iter_content.return_value = [b'<html><head><title>Gaza ceasefire agreement</title></head><body>PRIVATE FULL ARTICLE</body>']
            session = MagicMock()
            session.get.return_value.__enter__.return_value = response
            fetcher.robot_client.session = session
            first = fetcher.fetch(URL, MEDIA)
            self.assertEqual(fetcher.fetch(URL, MEDIA), first)
            self.assertEqual(session.get.call_count, 1)
            self.assertNotIn('PRIVATE FULL ARTICLE', json.dumps(first))
            self.assertFalse(first['body_transmitted_to_api'])

    def test_schema_and_url_grounding_do_not_replace_literal_support(self):
        a = validate_v2(output(), record(), MEDIA, event(), EvidenceStore())
        self.assertEqual(a['analysis_status'], 'insufficient_evidence')
        self.assertEqual(a['validation']['verified_source_statement_links'], 0)

    def test_partial_requires_real_source_link_and_verified_publication(self):
        a = validate_v2(output(), record(), MEDIA, event(), EvidenceStore([snapshot()]))
        self.assertEqual(a['analysis_status'], 'partial')
        self.assertEqual(a['validation']['verified_source_statement_links'], 1)
        self.assertEqual(a['validation']['independently_verified_facts'], 0)

    def test_out_of_period_news_cannot_be_partial(self):
        s = snapshot()
        s['published_at'] = '2024-05-31'
        a = validate_v2(output(), record(), MEDIA, event(), EvidenceStore([s]))
        self.assertEqual(a['analysis_status'], 'insufficient_evidence')

    def test_incomplete_response_cannot_be_partial(self):
        r = record()
        r['response_status'] = 'incomplete'
        a = validate_v2(output(), r, MEDIA, event(), EvidenceStore([snapshot()]))
        self.assertEqual(a['analysis_status'], 'insufficient_evidence')

    def test_inference_admission_is_not_relaxed_relative_to_v1(self):
        content = output()
        content.uncertainty = ['기사 내용을 추정했다.']
        a = validate_v2(content, record(), MEDIA, event(), EvidenceStore([snapshot()]))
        self.assertEqual(a['analysis_status'], 'insufficient_evidence')
        self.assertEqual(a['fact_candidates'], [])
        self.assertEqual(a['validation']['verified_source_statement_links'], 0)

    def test_duplicate_literal_statements_do_not_inflate_verified_links(self):
        content = output()
        content.claims = [content.fact_candidates[0].model_copy(deep=True)]
        a = validate_v2(content, record(), MEDIA, event(), EvidenceStore([snapshot()]))
        self.assertEqual(a['validation']['verified_source_statement_links'], 1)
        self.assertEqual(a['validation']['item_checks'][1]['reason'], 'duplicate_statement_not_counted_twice')

    def test_api_budget_cache_and_body_never_entering_request(self):
        with TemporaryDirectory() as tmp:
            experiment = experiment_fixture(Path(tmp))
            client = FakeClient()
            experiment.offline_plan()
            experiment.run_needed(client)
            experiment.run_needed(client)
            self.assertEqual(len(client.calls), 5)
            self.assertTrue(all('DO_NOT_TRANSMIT_THIS_BODY' not in json.dumps(c) for c in client.calls))
            with self.assertRaises(RuntimeError):
                experiment._request(client, {**MEDIA, 'media_id': 'sixth'}, {})
            self.assertEqual(len(client.calls), 5)

    def test_sufficient_existing_literal_evidence_avoids_api_entirely(self):
        with TemporaryDirectory() as tmp:
            experiment = experiment_fixture(Path(tmp), reusable=True)
            client = FakeClient()
            plan = experiment.offline_plan()
            self.assertTrue(all(not p['api_needed'] for p in plan))
            experiment.run_needed(client)
            self.assertEqual(len(client.calls), 0)
