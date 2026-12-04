"""Explicit one-off generation of the reviewed Consilium dispatch, outside Streamlit."""
import json
import sys
from pathlib import Path
from time import perf_counter
from typing import Literal

from dotenv import dotenv_values
from openai import OpenAI

from agents.neutral_synthesis import readiness, synthesize
from schemas.neutral_news import EditorialPlan
from workflows.agent_runner import save
from workflows.agent_tools import FUNCTION
from workflows.news_agent import Budget

ROOT = Path(__file__).resolve().parents[1]
EVENT_ID = 'editorial_eu_uk_gaza_20261120'
SOURCE = 'https://www.consilium.europa.eu/en/meetings/international-summit/2026/11/20/'
CREDIT = '© European Union, 2026 · 유럽이사회(Consilium) 회의 결과의 한국어 편집 요약'
# Authored factual cards from the Council's own results page. Excludes quotations
# from the joint declaration, audiovisual material and third-party material.
FACTS = {
    'summit-aid': ('EU·영국 정상회의서 가자지구 구호·재건 공조 논의',
                   '유럽이사회에 따르면, EU와 영국 정상은 11월 20일 브뤼셀에서 가자지구 구호·복구·재건을 위한 국제 공조를 촉구했습니다.'),
    'summit-team': ('EU·영국 정상, Team Gaza 이니셔티브 환영',
                    '유럽이사회는 양측 정상이 가자지구 지원을 위한 Team Gaza 이니셔티브를 환영했다고 밝혔습니다.'),
}


class SummitPlan(EditorialPlan):
    headline_id: Literal['summit-aid', 'summit-team']
    body_ids: list[Literal['summit-aid', 'summit-team']]


def generate(client, budget):
    cards = {
        sid: {'title': title, 'body': body, 'context_tags': [],
              'citation': {'supporting_statement_ids': [sid], 'supporting_evidence_ids': [sid + '-source'],
                           'source_urls': [SOURCE], 'source_article_ids': ['consilium-20261120'],
                           'source_origin': ['유럽이사회'], 'verification_status': 'SINGLE_SOURCE_SUPPORTED',
                           'semantic_support_status': 'reviewed_official_attribution',
                           'attribution_required': True, 'attribution_preserved': True}}
        for sid, (title, body) in FACTS.items()
    }
    tool = FUNCTION | {'description': 'Retrieve approved editorial evidence for the EU–UK summit on Gaza aid.'}
    messages = [{'role': 'user', 'content': 'Retrieve the EU–UK summit evidence on Gaza aid and reconstruction. Plan a Korean attributed briefing from those cards only.'}]
    budget.reserve('openai')
    first = client.responses.create(model='gpt-5.4-mini', input=messages, tools=[tool],
                                    tool_choice={'type': 'function', 'name': tool['name']},
                                    store=False, max_output_tokens=400)
    budget.tokens(first.usage)
    calls = [item for item in first.output if item.type == 'function_call']
    if len(calls) != 1 or calls[0].name != tool['name']:
        raise ValueError('unexpected_function_call')
    query = json.loads(calls[0].arguments).get('query')
    if not isinstance(query, str) or not any(term in query.casefold() for term in ('gaza', '가자')):
        raise ValueError('evidence_not_found')
    messages.extend(item.model_dump(exclude_none=True) for item in first.output)
    messages.append({'type': 'function_call_output', 'call_id': calls[0].call_id,
                     'output': json.dumps({'cards': cards, 'credit': CREDIT,
                                           'limit': readiness(cards)['sentence_limit']}, ensure_ascii=False)})
    messages.append({'role': 'user', 'content': 'Select summit-aid as the headline and first sentence. Include summit-team if useful. Return only the approved IDs.'})
    budget.reserve('openai')
    final = client.responses.parse(model='gpt-5.4-mini', input=messages, text_format=SummitPlan,
                                   store=False, max_output_tokens=400)
    budget.tokens(final.usage)
    if final.output_parsed is None:
        raise ValueError('missing_structured_plan')
    news, validation = synthesize({'event_id': EVENT_ID, 'event_title': FACTS['summit-aid'][0]},
                                  cards, final.output_parsed, engine='A_openai_structured_planner')
    if news.generation_level != 1 or not validation['rule_validation_passed']:
        raise ValueError('invalid_official_briefing')
    return news, final.output_parsed, validation


def main():
    key = dotenv_values(ROOT / '.env').get('OPENAI_API_KEY')
    budget = Budget()
    start = perf_counter()
    result = {'event_id': EVENT_ID, 'source': SOURCE, 'credit': CREDIT, 'model': 'gpt-5.4-mini',
              'external_input_scope': 'independently authored facts from Council-owned results page',
              'reuse_terms': 'https://www.consilium.europa.eu/en/about-site/copyright/'}
    try:
        if not key:
            raise ValueError('missing_openai_key')
        news, plan, validation = generate(OpenAI(api_key=key, max_retries=0, timeout=40), budget)
        result.update(status='validated', plan=plan.model_dump(), validation=validation,
                      brief=news.neutral_brief, level=news.generation_level)
    except Exception as exc:
        reason = str(exc) if str(exc) in {'missing_structured_plan', 'invalid_official_briefing',
                                            'invalid_body_length_or_duplicate',
                                            'unknown_evidence_or_headline_body_mismatch'} else None
        result.update(status='failed', error_type=type(exc).__name__, reason=reason,
                      http_status=getattr(exc, 'status_code', None))
    result.update(requests=budget.counts['openai'], usage=budget.usage,
                  elapsed_seconds=round(perf_counter() - start, 3))
    save(ROOT / 'outputs/logs/phase12_1_official_brief_validated.json', result)
    print(result['status'], result['requests'])
    return 0 if result['status'] == 'validated' else 1


if __name__ == '__main__':
    sys.exit(main())
