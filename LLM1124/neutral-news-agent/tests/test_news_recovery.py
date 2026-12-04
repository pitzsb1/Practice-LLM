import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from dashboard.editorial import dispatches, live_report
from dashboard.permissions import reviewed_fields


class NewsRecoveryTests(unittest.TestCase):
    def test_reviewed_feed_contains_level_zero_and_attributed_briefs(self):
        stories = dispatches()
        self.assertGreaterEqual(len(stories), 3)
        self.assertIn(0, [story['generation_level'] for story in stories])
        self.assertTrue(any(story.get('neutral_brief') for story in stories))
        for story in stories:
            self.assertLessEqual(date.fromisoformat(story['event_date']), date.fromisoformat(story['reviewed_on']))
            self.assertEqual(story['confirmed_independent_origin_count'], 0)
            self.assertTrue(all(ref['url'].startswith('https://') for ref in story['sources']))

    def test_reviewed_fields_do_not_fall_back_to_blanket_permission(self):
        row = {'provenance': 'original_editorial', 'display_permission': 'allowed',
               'overview': 'self-authored', 'title': 'unreviewed', 'article_body': 'private',
               'field_permissions': {'overview': 'allowed', 'article_body': 'allowed'}}
        keys = ('overview', 'title', 'article_body')
        self.assertEqual(reviewed_fields(row, 'original_editorial', keys), {'overview': 'self-authored'})
        self.assertEqual(reviewed_fields(row, 'direct_reference', keys), {})
        self.assertEqual(reviewed_fields(row | {'synthetic': True}, 'original_editorial', keys), {})

    def test_missing_brief_permission_preserves_reviewed_discovery(self):
        from dashboard import editorial

        event = {
            'provenance': 'original_editorial',
            'event_id': 'example',
            'neutral_title': '편집 제목',
            'overview': '편집 개요',
            'event_date': '2026-11-29',
            'reviewed_on': '2026-11-30',
            'generation_level': 1,
            'neutral_brief': '미확인 브리핑',
        }
        event['field_permissions'] = dict.fromkeys(event.keys() - {'neutral_brief'}, 'allowed')
        reference = {'provenance': 'direct_reference', 'name': '출처', 'kind': 'official',
                     'url': 'https://example.com/report', 'terms_url': 'https://example.com/terms'}
        reference['field_permissions'] = dict.fromkeys(reference, 'allowed')
        event['sources'] = [reference]
        with patch.object(editorial, 'read', return_value=[event]):
            outcome, = dispatches()
        self.assertEqual(outcome['generation_level'], 0)
        self.assertNotIn('neutral_brief', outcome)

    def test_news_can_be_opened_with_research_scope_disabled(self):
        with patch('dashboard.lab.run') as run:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
            app.toggle(key='research_scope').set_value(False).run()
            app.button(key='detail-editorial_gaza_flood_response_20261126').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state.page, '02 / THE BRIEFING')
            self.assertTrue(any('1만 780가구' in entry.value for entry in app.markdown))
            self.assertTrue(any('ochaopt.org' in entry.proto.url for entry in app.get('link_button')))
            run.assert_not_called()

    def test_completed_session_projects_live_candidates(self):
        report = live_report({'summary': {'execution_mode': 'live', 'run_id': 'new',
                             'discovery_events': [{'article_count': 2}], 'generation_level': 0}})
        self.assertEqual(report['run_id'], 'new')
        self.assertEqual(report['events'], [{'article_count': 2}])
