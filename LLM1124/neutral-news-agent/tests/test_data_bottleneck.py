import unittest
from tools.cross_verification_evidence import unpack_details
from tools.news_content_quality import assess
from workflows.data_bottleneck import content_scope, detail_params, rights_for


class DataBottleneckTests(unittest.TestCase):
    def test_detail_request_batches_unique_uris_and_requests_body(self):
        params=detail_params(['1','1','2','3','4','5','6'])
        self.assertEqual(params['articleUri'],['1','2','3','4','5'])
        self.assertEqual(params['infoArticleBodyLen'],-1)
        self.assertEqual(params['action'],'getArticle')
        self.assertEqual(unpack_details({'1':{'info':{'uri':'1','title':'News','body':'Body'}}})['1']['body'],'Body')

    def test_scope_never_treats_untruncated_as_confirmed_complete(self):
        body='Army officials announced military talks and future troop policy. '*6
        quality=assess('Army officials announced military talks',body)
        self.assertEqual(content_scope({'body':body},quality),'PARTIAL_ARTICLE')
        self.assertEqual(content_scope({'subtitle':'Subtitle'},assess('Title','')),'HEADLINE_AND_SUBTITLE')

    def test_private_local_processing_separate_from_storage_and_display(self):
        policy={'temporary_processing_permission':'conditional','private_evaluation_conditions_satisfied':True}
        flags=rights_for({},policy,True)
        self.assertTrue(flags['local_evaluation'])
        self.assertEqual(flags['raw_storage'],'unknown')
        self.assertEqual(flags['external_llm'],'unknown')
        self.assertEqual(flags['brief_display'],'unknown')
        self.assertFalse(rights_for({},policy,False)['local_evaluation'])

    def test_publisher_purposes_can_remain_prohibited_independently(self):
        result=rights_for({'link':False},{},False,{'local_processing_allowed':'allowed',
              'raw_storage_allowed':'prohibited','external_llm_processing_allowed':'prohibited',
              'derived_output_allowed':'allowed','local_display_allowed':'unknown'})
        self.assertEqual(result['temporary_local'],'allowed')
        self.assertEqual(result['raw_storage'],'prohibited')
        self.assertEqual(result['derived_storage'],'allowed')
        self.assertEqual(result['brief_display'],'unknown')

    def test_title_analysis_does_not_enter_claim_verification(self):
        from unittest.mock import patch
        from workflows.data_bottleneck import BottleneckPipeline, MultiSourcePipeline
        pipe=BottleneckPipeline.__new__(BottleneckPipeline)
        pipe.frames={'a':'headline','b':'body'}
        pipe.content={'a':({},'headline',{}),'b':({},'body',{})}
        pipe.scope={'a':'HEADLINE_ONLY','b':'PARTIAL_ARTICLE'}
        pipe.private_frames={}
        pipe.provider_authors={}
        calls=[]
        def evaluate(self):
            calls.append(set(self.frames))
            self.verdicts=[]
        with patch.object(MultiSourcePipeline,'verification',evaluate):
            self.assertEqual(pipe.verification(),0)
        self.assertEqual(calls,[{'b'},{'b'}])
        self.assertEqual(set(pipe.frames),{'a','b'})
