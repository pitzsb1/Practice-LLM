from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from workflows.automated_news import Pipeline
from workflows.korean_briefing import KoreanBatch, ReviewBatch, approved_input, fingerprint, localize


class KoreanBriefingTests(TestCase):
    def setUp(self):
        self.policy={'source_name':'외무부','official_domain':'example.gov',
                     'external_llm_processing_allowed':'allowed','derived_output_allowed':'allowed',
                     'local_display_allowed':'allowed'}
        self.row={'event_id':'event','event_date':'2026-11-30','local_display_policy':'public-office',
                  'neutral_title':'New programme announced','neutral_brief':'The office announced a new programme.',
                  'generation_level':1,'validation':{'rule_validation_passed':True},
                  'sources':[{'url':'https://example.gov/news','supports_brief':True}],
                  'citations':[{'generated_sentence_id':'body-1',
                     'generated_sentence':'The office announced a new programme.',
                     'source_urls':['https://example.gov/news'],'supporting_evidence_ids':['published-evidence']}]}
        self.policies={'public-office':self.policy}
        self.draft=KoreanBatch(items=[{'event_id':'event','title':'외무부, 새 지원 사업 발표',
            'sentences':[{'citation_id':'body-1','text':'외무부는 새 지원 사업을 발표했다고 밝혔다.'}],
            'emphasis':'근거와 별개인 문장이 저장되지 않아야 한다.'}])
        self.review=ReviewBatch(items=[{'event_id':'event','decision':'pass','meaning':True,'entities':True,
            'dates_and_quantities':True,'attribution':True,'modality_and_uncertainty':True,'citation_support':True}])

    def translate(self, draft, review):
        client=Mock()
        client.responses.parse.side_effect=[SimpleNamespace(output_parsed=item,usage=None) for item in (draft,review)]
        reserve=Mock()
        result=localize([self.row],self.policies,client,reserve,Mock())
        return result, reserve.call_count

    def test_future_translation_keeps_identifier_and_checks_approval(self):
        result,calls=self.translate(self.draft,self.review)
        self.assertEqual(calls,2)
        self.assertEqual(result['event']['sentences'][0]['citation_id'],'body-1')
        self.assertEqual(result['event']['emphasis'], result['event']['sentences'][0]['text'])
        self.assertEqual(result['event']['fingerprint'],fingerprint(self.row))

    def test_review_rejects_and_does_not_fall_back_to_english(self):
        self.review.items[0].citation_support=False
        self.assertEqual(self.translate(self.draft,self.review),({},2))
        self.draft.items[0].title='The office announced a new programme'
        self.assertEqual(self.translate(self.draft,self.review),({},1))

    def test_restricted_source_and_wrong_provenance_never_transmitted(self):
        self.policy['external_llm_processing_allowed']='unknown'
        self.assertEqual(self.translate(self.draft,self.review),({},0))
        self.policy['external_llm_processing_allowed']='allowed'
        self.row['citations'][0]['source_urls']=['https://unreviewed.example/blog']
        self.assertIsNone(approved_input(self.row,self.policies))

    def test_automatic_pipeline_persists_translation_separately(self):
        with TemporaryDirectory() as temp:
            pipeline=object.__new__(Pipeline)
            pipeline.root=Path(temp)
            pipeline.generated=[self.row]
            pipeline.policies=self.policies
            pipeline.errors=[]
            pipeline.budget=Mock(used={'openai':0})
            version={'event':{'fingerprint':fingerprint(self.row)}}
            with patch('workflows.automated_news.dotenv_values',return_value={'OPENAI_API_KEY':'fixture'}), patch(
                'workflows.automated_news.OpenAI'
            ), patch('workflows.automated_news.localize',return_value=version) as translate:
                pipeline.localize_generated()
                pipeline.localize_generated()
            translate.assert_called_once()
            self.assertEqual(pipeline.generated[0]['neutral_title'],'New programme announced')
            self.assertTrue((pipeline.root/'data/processed/automated_pipeline/korean_presentations.json').is_file())
