"""Check Phase 09 evidence and rendering boundaries offline."""
import unittest
from unittest.mock import Mock
from agents.neutral_synthesis import generate_news, openai_plan, render_card, readiness, template_plan
from tools.generation_validator import validate_output


class NeutralSynthesisTests(unittest.TestCase):
    def setUp(self):
        self.card = render_card({
            'statement': {'action': 'meeting', 'subject': '하린', 'object': '서온',
                          'time': 'Tuesday', 'modality': 'planned_or_conditional', 'negation': True},
            'verification': {'verification_status': 'SINGLE_SOURCE_SUPPORTED',
                             'semantic_support_status': 'synthetic'},
            'member_ids': ['s'], 'refs': [{'origin_id': '가상 기록실', 'relation': 'supports',
            'evidence_id': 'e', 'article_id': 'a', 'source_url': 'https://example.invalid'}],
        })
        self.cards = {'s': self.card}
        self.payload = {'event_id': 'fixture', 'event_title': '가상 회동'}

    def test_private_input_does_not_dispatch_to_openai(self):
        client = Mock()
        news, report = generate_news(self.payload, self.cards, client=client, ledger=[])
        client.responses.parse.assert_not_called()
        self.assertTrue(report['rule_validation_passed'])
        self.assertIn('만나지 않을 가능성', news.neutral_brief)

    def test_validator_rejects_changed_modality_and_new_number(self):
        news, _ = generate_news(self.payload, self.cards)
        news.neutral_brief = '두 사람은 이미 3번 만났다.'
        self.assertFalse(validate_output(news, template_plan(self.cards, readiness(self.cards)),
                                         self.cards)['rule_validation_passed'])

    def test_explicit_external_gate_and_budget(self):
        with self.assertRaises(PermissionError):
            openai_plan(Mock(), '', self.cards, readiness(self.cards), external_allowed=False, ledger=[])
        with self.assertRaises(RuntimeError):
            openai_plan(Mock(), '', self.cards, readiness(self.cards), external_allowed=True, ledger=[{}]*5)

    def test_empty_evidence_routes_to_level_zero(self):
        news, _ = generate_news(self.payload, {})
        self.assertEqual(news.generation_level, 0)
        self.assertIsNone(news.neutral_title)


if __name__ == '__main__':
    unittest.main()
