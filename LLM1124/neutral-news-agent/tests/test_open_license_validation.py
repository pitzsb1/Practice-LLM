from unittest import TestCase
from bs4 import BeautifulSoup
from workflows.open_license_validation import license_for


class OpenLicenseTests(TestCase):
    def setUp(self):
        self.source={'source_id':'opendemocracy','open_license':{'eligible':True,'license_path':'by-nc/4.0'},
                     'policy_reference':'https://example.org/policy','policy_checked_at':'2026-12-01','limitations':'scope'}
        self.html='<p>This article is published under a <a href="https://creativecommons.org/licenses/by-nc/4.0/">Creative Commons licence</a></p>'

    def check(self, html, author='A Reporter', body='Original articles'):
        return license_for(self.source,BeautifulSoup(html,'html.parser'),author,body)

    def test_article_approval_is_scope_specific(self):
        result=self.check(self.html)
        self.assertTrue(result['article_specific_license'])
        self.assertEqual(result['temporary_local_processing_allowed'],'allowed')
        self.assertEqual(result['raw_storage_allowed'],'unknown')

    def test_conflicting_and_wire_terms_block_open_licence(self):
        self.assertFalse(self.check(self.html,body='Reuters reported the story')['article_specific_license'])
        self.assertFalse(self.check(self.html+'<a href="https://creativecommons.org/licenses/by-nd/4.0/">Exception</a>')['article_specific_license'])

    def test_missing_item_licence_is_unknown(self):
        result=self.check('<p>Public access</p>')
        self.assertEqual(result['external_llm_processing_allowed'],'unknown')

    def test_article_author_uses_article_metadata_not_organization(self):
        from workflows.open_license_validation import article_author
        soup=BeautifulSoup('''<script type="application/ld+json">{"@graph":[
          {"@type":"Organization","name":"Publisher"},
          {"@type":"NewsArticle","author":[{"name":"Reporter"}]}]}</script>''','html.parser')
        self.assertEqual(article_author(soup),'Reporter')

    def test_public_http_reservation_is_persistent(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from workflows.automated_news import SharedBudget
        with TemporaryDirectory() as temp:
            ledger=Path(temp)/'budget.json'
            budget=SharedBudget(ledger,{'http':1})
            budget.reserve('http')
            self.assertEqual(budget.counts['http'],1)
            with self.assertRaises(RuntimeError):
                SharedBudget(ledger,{'http':1}).reserve('http')
