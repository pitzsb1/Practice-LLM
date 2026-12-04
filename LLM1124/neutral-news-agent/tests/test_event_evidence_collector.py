import unittest,tempfile
from pathlib import Path
from test_latest_news_collection import article
from tools.event_evidence_collector import evidence_record,extract_allowed,PublisherMetadataVerifier


class EventEvidenceTests(unittest.TestCase):
    def test_title_only_not_full_text(self):
        e=evidence_record(article())
        self.assertEqual(e['evidence_level'],'metadata_only')
        self.assertFalse(e['full_article_analysis_ready']);self.assertFalse(e['body_stored'])

    def test_authorized_feed_excerpt_scoped(self):
        e=evidence_record(article(description='A short source-provided RSS description.',storage_permission='allowed'))
        self.assertEqual(e['evidence_level'],'excerpt_only');self.assertTrue(e['excerpt_content_analysis_usable'])
        self.assertEqual(e['external_api_permission'],'unknown');self.assertFalse(e['full_article_analysis_ready'])

    def test_full_text_extract_permission_gate(self):
        self.assertFalse(extract_allowed({}));self.assertFalse(extract_allowed({'body_access_permission':'allowed'}))
        self.assertTrue(extract_allowed(dict.fromkeys(('body_access_permission','body_processing_permission','body_storage_permission'),'allowed')))

    def test_no_retry_of_cached_failed_head(self):
        with tempfile.TemporaryDirectory()as d:
            verifier=PublisherMetadataVerifier(Path(d)/'head.json')
            verifier.records=[{'url':'https://example.com/a','status':'http_403'}]
            verifier.client=None
            self.assertEqual(verifier.verify('https://example.com/a','example.com')['status'],'http_403')

    def test_cross_domain_head_never_requested(self):
        with tempfile.TemporaryDirectory()as d:
            verifier=PublisherMetadataVerifier(Path(d)/'head.json')
            self.assertEqual(verifier.verify('https://example.com.evil/a','example.com')['status'],'invalid_domain')

    def test_wire_annotation_not_independence(self):
        e=evidence_record(article(wire_service='Associated Press'))
        self.assertEqual(e['wire_service'],'Associated Press');self.assertEqual(e['independence_status'],'unknown')
