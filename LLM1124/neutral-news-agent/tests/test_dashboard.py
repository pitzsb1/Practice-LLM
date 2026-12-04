"""Integration checks with the actual Streamlit entry point and saved research data."""
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from dashboard import data_loader as data, lab
from dashboard.permissions import allowed, brief_projection

ROOT = Path(__file__).resolve().parents[1]


class DashboardTests(unittest.TestCase):
    def open(self, page='01'):
        at = AppTest.from_file(str(ROOT/'app.py'),default_timeout=20)
        at.query_params['page']=page
        return at.run()

    def test_page_navigation_and_no_automatic_runs(self):
        with patch('dashboard.lab.run') as run:
            app=self.open()
            selected=app.session_state.event
            for label in ['02 / THE BRIEFING','03 / MEDIA LENS','04 / THE EVIDENCE',
                          '05 / METHODOLOGY','01 / FRONT PAGE']:
                app.radio(key='page').set_value(label).run()
                self.assertFalse(app.exception, label)
                self.assertEqual(app.session_state.event,selected)
            run.assert_not_called()
            self.assertIn('NO OTHER LAND',' '.join(x.proto.body for x in app.get('html')))

    def test_hero_buttons_and_statement_filter(self):
        app=self.open()
        app.button(key='archive-event_c13e1ed69cd00ede').click().run()
        app.radio(key='page').set_value('01 / FRONT PAGE').run()
        app.button[1].click().run()
        self.assertEqual(app.session_state.page,'04 / THE EVIDENCE')
        app.selectbox(key='statement_filter').set_value('SINGLE_SOURCE_SUPPORTED').run()
        self.assertTrue(any('10개 기록' in c.value for c in app.caption))
        app.selectbox(key='statement_filter').set_value('CORROBORATED').run()
        self.assertTrue(any('0개 기록' in c.value for c in app.caption))

    def test_permission_projection_and_links(self):
        self.assertFalse(allowed({'display_permission':'unknown'},research=True))
        self.assertFalse(allowed({'display_permission':'allowed','execution_mode':'synthetic'}))
        story={'event_id':'example','generation_level':1,'display_permission':'allowed',
               'neutral_title':'검증 링크 시험','neutral_brief':'시험',
               'raw_text':'private marker','citations':[{'generated_sentence_id':'title',
               'source_urls':['https://example.com/news','javascript:alert(1)']}]}
        self.assertNotIn('raw_text',brief_projection(story))
        with patch('dashboard.data_loader.automated_news',return_value=[]), patch('dashboard.editorial.read',return_value=[]), patch('dashboard.data_loader.public_news',return_value=[brief_projection(story)]),              patch('dashboard.data_loader.research_index',return_value=[]):
            app=self.open('02')
            elements=app.get('link_button')
            self.assertEqual(len(elements),1)
            self.assertEqual(elements[0].proto.url,'https://example.com/news')

    def test_public_mode_does_not_read_private_event(self):
        app=self.open('04')
        with patch('dashboard.data_loader.research_index',side_effect=AssertionError),              patch('dashboard.data_loader.research_event',side_effect=AssertionError):
            app.toggle(key='research_scope').set_value(False).run()
            self.assertFalse(app.exception)
        self.assertEqual(data.public_news(),[])

    def test_replay_button_generates_session_result_without_api(self):
        app=self.open('05')
        with patch('requests.sessions.Session.request',side_effect=AssertionError('unexpected network')):
            app.button(key='lab_run').click().run()
        self.assertFalse(app.exception)
        result=app.session_state.lab_result_replay
        self.assertEqual(result['summary']['generation_level'],1)
        self.assertTrue(all(v==0 for v in result['usage']['requests'].values()))
        app.run()
        self.assertEqual(result['summary']['run_id'],app.session_state.lab_result_replay['summary']['run_id'])

    def test_live_button_requires_click_and_passes_budget(self):
        app=self.open('05')
        with patch('dashboard.lab.run') as run:
            app.radio(key='lab_mode').set_value('LIVE').run()
            run.assert_not_called()
        with patch('workflows.agent_runner.run_agent') as runner,              patch('dotenv.dotenv_values',return_value={'NEWSAPI_AI_KEY':'fixture'}):
            runner.return_value=({'execution_status':'limited'},
                                 {'node_execution_history':[],'api_usage':{},'api_budget':{}},None,{})
            lab.run('live')
            budget=runner.call_args.kwargs['budget']
            self.assertEqual(budget.counts['newsapi_ai'],0)
            for _ in range(10):
                budget.reserve('newsapi_ai')
            with self.assertRaises(RuntimeError):
                budget.reserve('newsapi_ai')

    def test_concurrent_run_is_rejected_before_external_calls(self):
        self.assertTrue(lab._LOCK.acquire(blocking=False))
        try:
            with self.assertRaises(lab.RunInProgress):
                lab.run('live')
        finally:
            lab._LOCK.release()
