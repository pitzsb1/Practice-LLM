"""Explicit tool dispatch for a synthetic, independent evidence corpus."""
import json
from time import perf_counter

from agents.neutral_synthesis import render_card
from schemas.neutral_news import EditorialPlan

FUNCTION = {
    'type': 'function', 'name': 'retrieve_evidence_candidates',
    'description': 'Search the synthetic workshop evidence catalogue by topic.',
    'strict': True,
    'parameters': {'type': 'object', 'properties': {'query': {'type': 'string'}},
                   'required': ['query'], 'additionalProperties': False},
}


def synthetic_exchange(client, budget):
    """Run the model → tool → model protocol. This tool has no network access."""
    start = perf_counter()
    row = {
        'statement': {'action': 'meeting', 'subject': '이루', 'object': '보담',
                      'modality': 'reported_past', 'negation': False, 'time': 'Tuesday'},
        'verification': {'verification_status': 'SINGLE_SOURCE_SUPPORTED',
                         'semantic_support_status': 'synthetic_fixture'},
        'member_ids': ['fixture-statement'],
        'refs': [{'article_id': 'fixture-article', 'origin_id': '가상 공방 기록실',
                  'evidence_id': 'fixture-evidence', 'relation': 'supports',
                  'source_url': 'https://example.invalid/workshop'}],
    }
    card = render_card(row)
    query = [{'role': 'user', 'content': 'Search for the fictional workshop meeting, then plan a one-sentence brief.'}]
    budget.reserve('openai')
    first = client.responses.create(model='gpt-5.4-mini', input=query, tools=[FUNCTION],
                                    tool_choice={'type': 'function', 'name': FUNCTION['name']},
                                    store=False, max_output_tokens=500)
    budget.tokens(first.usage)
    calls = [item for item in first.output if item.type == 'function_call']
    if len(calls) != 1 or calls[0].name != FUNCTION['name']:
        raise ValueError('unexpected_function_call')
    call = calls[0]
    arguments = json.loads(call.arguments)
    term = arguments.get('query')
    if not isinstance(term, str) or not term.strip() or len(term) > 160:
        raise ValueError('invalid_synthetic_query')
    # The catalogue has one topical passage. An unmatched query yields an empty result.
    matches = any(word in term.casefold() for word in ('workshop', 'meeting', '공방', '회동', '이루', '보담'))
    cards = {'fixture-statement': card} if matches else {}
    tool_output = {'cards': [{'id': key, **value} for key, value in cards.items()],
                   'limit': 1, 'scope': 'independently_authored_synthetic'}
    if not cards:
        raise ValueError('synthetic_retrieval_empty')
    # Replay the returned invocation items, then attach the corresponding tool result.
    continued = query + [item.model_dump(exclude_none=True) for item in first.output]
    continued += [{'type': 'function_call_output', 'call_id': call.call_id,
                   'output': json.dumps(tool_output, ensure_ascii=False)}]
    continued += [{'role': 'user', 'content': 'Return headline_id and body_ids using the retrieved card ID only.'}]
    budget.reserve('openai')
    last = client.responses.parse(model='gpt-5.4-mini', input=continued, text_format=EditorialPlan,
                                  store=False, max_output_tokens=500)
    budget.tokens(last.usage)
    if last.output_parsed is None:
        raise ValueError('missing_synthetic_structured_plan')
    return cards, last.output_parsed, {'status': 'tool_result_returned', 'tool': call.name,
        'query': term, 'mock_tool_executions': 1, 'retrieved_evidence_ids': ['fixture-evidence'],
        'seconds': round(perf_counter() - start, 3)}
