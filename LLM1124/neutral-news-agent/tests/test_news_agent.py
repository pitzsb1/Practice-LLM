"""Graph routing and checkpoint tests without live network calls."""
from pathlib import Path
import unittest
from unittest.mock import patch

from workflows.agent_runner import checkpoint_test
from workflows.news_agent import NewsAgent, LIMITS


ROOT = Path(__file__).resolve().parents[1]


class NewsAgentTests(unittest.TestCase):
    def test_replay_validates_citations_and_stays_private(self):
        agent = NewsAgent(ROOT, 'replay')
        state = agent.run()
        self.assertEqual(state['generation_level'], 1)
        self.assertEqual(state['api_usage'], dict.fromkeys(LIMITS, 0))
        self.assertTrue(agent.work['validation']['graph_citation_passed'])
        self.assertEqual(agent.work['news']['display_permission'], 'unknown')
        self.assertEqual(len(agent.work['news']['source_list']), 1)

    def test_no_event_terminates_without_retrieval(self):
        agent = NewsAgent(ROOT, 'replay')
        agent.discovery = lambda state: (agent.work.update(discovered_events={}) or 'selection', 'fixture', 0, 0)
        state = agent.run()
        self.assertEqual(state['execution_status'], 'limited')
        self.assertNotIn('retrieval', state['record_counts'])

    def test_citation_missing_retries_once_then_limits(self):
        agent = NewsAgent(ROOT, 'replay')
        draft = agent.synthesis
        def remove_citation(state):
            route = draft(state)
            agent.work['draft']['citations'].pop()
            return route
        agent.synthesis = remove_citation
        state = agent.run()
        self.assertEqual(state['generation_retry_count'], 1)
        self.assertEqual(state['execution_status'], 'limited')
        self.assertNotIn('news', agent.work)

    def test_search_budget_and_permissions(self):
        agent = NewsAgent(ROOT, 'live')
        state = agent.initial()
        agent.work['remaining'] = 10
        self.assertFalse(agent.can_search(state)[0])
        agent.work['policy'] = {'private_evaluation_conditions_satisfied':True}
        self.assertTrue(agent.can_search(state)[0])
        self.assertFalse(agent.can_search(state | {'search_round':2})[0])
        agent.budget.counts['newsapi_ai'] = 10
        self.assertFalse(agent.can_search(state)[0])

    def test_graph_reenters_validation_and_stops_after_two_rounds(self):
        agent = NewsAgent(ROOT, 'live')
        agent.live_collection = lambda: []
        agent.live_discovery = lambda rows: [{'event_id':'fixture','representative_title':'Fixture'}]
        def retrieve():
            agent.work.update(remaining=10, policy={'private_evaluation_conditions_satisfied':True},
                              bodies={'temporary':{'text':'private fixture marker'}})
        agent.live_retrieve = retrieve
        agent.live_validate = lambda: 0
        agent.live_expand = lambda: 1
        state = agent.run()
        self.assertEqual(state['search_round'], 2)
        visits = [x['node_name'] for x in state['node_execution_history']]
        self.assertEqual(visits.count('content_validation'), 3)
        self.assertEqual(state['execution_status'], 'limited')
        self.assertNotIn('private fixture marker', str(list(agent.graph.get_state_history(agent.config))))
        self.assertNotIn('bodies', agent.work)

    def test_additional_search_failure_does_not_loop(self):
        agent = NewsAgent(ROOT, 'live')
        agent.live_collection = lambda: []
        agent.live_discovery = lambda rows: [{'event_id':'fixture','representative_title':'Fixture'}]
        agent.live_retrieve = lambda: agent.work.update(remaining=10, policy={'allowed':True})
        agent.live_validate = lambda: 0
        agent.live_expand = lambda: 0
        state = agent.run()
        self.assertEqual(state['search_round'], 1)
        self.assertEqual(state['execution_status'], 'limited')

    def test_checkpoint_resumes_without_private_payload(self):
        result = checkpoint_test(ROOT)
        self.assertEqual(result['pending'], ['retrieval'])
        self.assertEqual(result['resumed_status'], 'brief_generated')
        self.assertTrue(result['same_thread'])
        self.assertTrue(result['checkpoint_content_filter_passed'])
