"""Permission-gated editorial planning and deterministic evidence rendering."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo

from schemas.neutral_news import Citation, EditorialPlan, NeutralNews
from tools.evidence_selector import deduplicate, select_evidence
from tools.generation_validator import validate_output, validate_plan


NAMES = {'Netanyahu': '네타냐후', 'Eisenkot': '아이젠코트'}
DAYS = dict(zip(
    ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
    ['월요일', '화요일', '수요일', '목요일', '금요일', '토요일', '일요일'],
))
BUCKET = {
    'CORROBORATED': 'corroborated_information',
    'SINGLE_SOURCE_SUPPORTED': 'single_source_information',
    'ATTRIBUTED_CLAIM': 'attributed_claims',
    'CONFLICTING': 'conflicting_information',
}


def prepare(payload, relations, policies):
    selected, audit = select_evidence(payload, relations, policies)
    groups = deduplicate(selected)
    cards, skipped = {}, []
    for row in groups:
        card = render_card(row)
        if card is None:
            skipped.extend(row['member_ids'])
            continue
        cards[row['statement']['statement_id']] = card
    return selected, audit, groups, cards, skipped


def render_card(row):
    s, v = row['statement'], row['verification']
    status = v['verification_status']
    # A closed grammar avoids inferring unbound values from coarse Phase 08 records.
    if (
        s['action'] != 'meeting' or not s.get('subject') or not s.get('object')
        or s['subject'] == s['object'] or s.get('modality') not in ('reported_past', 'planned_or_conditional')
        or s.get('negation') is None or s.get('quantities') or s.get('location')
        or s.get('time') not in (None, *DAYS)
    ):
        return None
    names = [NAMES.get(x, x) for x in (s['subject'], s['object'])]
    participants = '·'.join(reversed(names)) if set(names) == {'네타냐후', '아이젠코트'} else '·'.join(names)
    when = DAYS.get(s.get('time'), '')
    if s['modality'] == 'planned_or_conditional':
        phrase = '만날 가능성이 있다' if not s['negation'] else '만나지 않을 가능성이 있다'
        headline = '회동 가능성' if not s['negation'] else '회동이 없을 가능성'
    else:
        phrase = '만났다' if not s['negation'] else '만나지 않았다'
        headline = '회동' if not s['negation'] else '회동하지 않아'
    origin_refs = {}
    for ref in row['refs']:
        origin_refs.setdefault((ref['origin_id'], ref['relation']), ref)
    origin_label = lambda origin: origin.removeprefix('wire:')
    supporting = [origin_label(origin) for origin, relation in origin_refs if relation == 'supports']
    source = ', '.join(supporting)
    time_prefix = f'{when} ' if when else ''
    described = f'{participants} 두 사람이 {time_prefix}{phrase}'
    required = status != 'CORROBORATED'
    if status == 'SINGLE_SOURCE_SUPPORTED':
        title = f'{source}, {participants} {time_prefix}{headline} 보도'
        body = f'{source}는 {described}고 보도했다.'
    elif status == 'CORROBORATED':
        title = f'{participants} {time_prefix}{headline}'
        body = f'{described}.'
    elif status == 'ATTRIBUTED_CLAIM':
        speaker = NAMES.get(s['attribution'], s['attribution'])
        title = f'{source} 보도 | {speaker}, {participants} {time_prefix}{headline} 언급'
        body = f'{source} 보도에 따르면 {speaker}는 {described}고 말했다.'
    else:
        opposing = ', '.join(origin_label(o) for o, rel in origin_refs if rel == 'contradicts')
        if s['modality'] != 'reported_past':
            return None
        reverse = '만났다' if s['negation'] else '만나지 않았다'
        title = f'{participants} {time_prefix}회동 여부에 대한 {source}·{opposing} 보도 엇갈려'
        body = f'{source}는 {described}고 보도했으나 {opposing}는 {participants} 두 사람이 {time_prefix}{reverse}고 보도했다.'
    refs = list(origin_refs.values())
    return {
        'title': title, 'body': body,
        'citation': {
            'supporting_statement_ids': list(dict.fromkeys(r.get('statement_id', s.get('statement_id', row['member_ids'][0])) for r in refs)),
            'supporting_evidence_ids': [r['evidence_id'] for r in refs],
            'source_article_ids': [r['article_id'] for r in refs],
            'source_urls': [r['source_url'] for r in refs],
            'source_origin': [r['origin_id'] for r in refs],
            'verification_status': status,
            'semantic_support_status': v['semantic_support_status'],
            'attribution_required': required, 'attribution_preserved': True,
        },
        'context_tags': s.get('reviewed_context_tags', []),
    }


def readiness(cards):
    states = {c['citation']['verification_status'] for c in cards.values()}
    tags = {tag for c in cards.values() if c['citation']['verification_status'] == 'CORROBORATED'
            for tag in c['context_tags']}
    if 'CORROBORATED' in states:
        level = 3 if {'core_action', 'background', 'related_claim'} <= tags and len(cards) >= 3 else 2
    else:
        level = int(bool(cards))
    return {'generation_level': level, 'sentence_limit': {0: 0, 1: 2, 2: 2, 3: 8}[level],
            'independent_semantic_review': False}


def template_plan(cards, level):
    order = {'CORROBORATED': 0, 'SINGLE_SOURCE_SUPPORTED': 1, 'ATTRIBUTED_CLAIM': 2, 'CONFLICTING': 3}
    ids = sorted(cards, key=lambda k: order[cards[k]['citation']['verification_status']])
    return EditorialPlan(headline_id=ids[0], body_ids=ids[:level['sentence_limit']])


def planning_input(cards, level):
    return json.dumps({
        'limit': level['sentence_limit'],
        'cards': [{'id': k, 'title': c['title'], 'sentence': c['body'],
                   'status': c['citation']['verification_status']} for k, c in cards.items()],
    }, ensure_ascii=False)


def local_plan(generator, prompt, cards, level):
    """Adapter for an installed local JSON generation callable."""
    plan = EditorialPlan.model_validate_json(generator(prompt, planning_input(cards, level)))
    validate_plan(plan, cards, level['sentence_limit'])
    return plan


def openai_plan(client, prompt, cards, level, *, external_allowed, ledger):
    if external_allowed is not True:
        raise PermissionError('structured_card_external_permission_required')
    for attempt in range(2):
        if len(ledger) >= 5:
            raise RuntimeError('openai_budget_exhausted')
        entry = {'attempt': attempt + 1, 'model': 'gpt-5.4-mini', 'status': 'reserved'}
        ledger.append(entry)
        try:
            response = client.responses.parse(
                model=entry['model'], store=False, text_format=EditorialPlan,
                input=[
                    {'role': 'system', 'content': prompt},
                    {'role': 'user', 'content': planning_input(cards, level)},
                ],
                max_output_tokens=1000,
            )
        except Exception as exc:
            entry.update(status='api_failure', error_type=type(exc).__name__,
                         http_status=getattr(exc, 'status_code', None))
            raise
        entry['usage'] = response.usage.model_dump() if response.usage else None
        plan = response.output_parsed
        try:
            if plan is None:
                raise ValueError('missing_structured_plan')
            validate_plan(plan, cards, level['sentence_limit'])
            entry['status'] = 'validated_plan'
            return plan
        except ValueError:
            entry['status'] = 'invalid_plan'
            prompt += '\nReturn only allowed IDs and keep the headline in the body.'
    raise ValueError('structured_plan_validation_failed')


def synthesize(payload, cards, plan=None, *, engine='C_template', display_permission='unknown'):
    level = readiness(cards)
    framing = payload.get('framing_comparison', [])
    first = framing[0] if framing else {}
    summary = {status: len(payload.get(bucket, [])) for bucket, status in {
        **{bucket: status for status, bucket in BUCKET.items()},
        'insufficient_evidence_information': 'INSUFFICIENT_EVIDENCE',
        'unsupported_information': 'UNSUPPORTED',
    }.items()}
    limits = ['원천 보도의 범위 안에서 읽어야 합니다. 독립적인 의미 검토는 별도로 필요합니다.']
    if summary['INSUFFICIENT_EVIDENCE']:
        limits.append(f'근거가 부족한 {summary["INSUFFICIENT_EVIDENCE"]}개 기록은 브리핑에서 제외했습니다.')
    categories = {bucket: [] for bucket in BUCKET.values()}
    citations, sources = [], {}
    title = brief = body = None
    if cards:
        plan = plan or template_plan(cards, level)
        validate_plan(plan, cards, level['sentence_limit'])
        title = cards[plan.headline_id]['title']
        lines = [cards[k]['body'] for k in plan.body_ids]
        brief = '\n'.join(lines[:2])
        body = '\n'.join(lines) if level['generation_level'] == 3 else None
        for pos, sid in enumerate([plan.headline_id, *plan.body_ids]):
            card = cards[sid]
            c = Citation(generated_sentence_id='title' if not pos else f'body-{pos}',
                         generated_sentence=card['title' if not pos else 'body'], **card['citation'])
            citations.append(c)
            if pos:
                categories[BUCKET[c.verification_status]].append(c.generated_sentence)
            for origin, article, url in zip(c.source_origin, c.source_article_ids, c.source_urls):
                sources.setdefault(origin, {'origin': origin, 'article_id': article, 'url': url})
    media = [x for event in framing for x in event.get('framing_differences', [])]
    news = NeutralNews(
        event_id=payload['event_id'], event_title=payload['event_title'],
        generated_at=datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
        article_count=first.get('article_count', 0), media_count=first.get('media_count', 0),
        country_count=first.get('country_count', 0),
        confirmed_independent_origin_count=payload.get('source_independence_summary', {}).get('confirmed_independent_origins', 0),
        generation_level=level['generation_level'], neutral_title=title, neutral_brief=brief,
        neutral_news_body=body, **categories, media_comparison=media,
        media_framing_comparison=media, source_list=list(sources.values()), citations=citations,
        uncertainty=['출처 보도와 독립 확인 여부를 구분합니다.'],
        verification_limitations=limits, limitations=limits,
        verification_summary=summary, generation_engine=engine if cards else 'D_insufficient',
        generation_status='generated_private_preview' if cards else 'insufficient_evidence_or_permission',
        validation_status='pending' if cards else 'not_applicable', display_permission=display_permission,
    )
    validation = validate_output(news, plan, cards) if cards else {
        'rule_validation_passed': None, 'semantic_validation': 'not_applicable', 'sentence_checks': {},
    }
    if cards and not validation['rule_validation_passed']:
        news.neutral_title = news.neutral_brief = news.neutral_news_body = None
        news.citations = []
        news.source_list = []
        for bucket in categories:
            setattr(news, bucket, [])
        news.generation_status = 'rejected_by_validation'
        news.validation_status = 'failed'
    elif cards:
        news.validation_status = 'rule_checks_passed_semantics_unreviewed'
    return news, validation


def synthetic_demo(prompt, key):
    if not key:
        return {'status': 'blocked_missing_api_key', 'ledger': []}
    from openai import OpenAI
    start = perf_counter()
    source = '가상 기록실'
    cards = {}
    for number, pair in enumerate([('하린', '서온'), ('나린', '도온')], 1):
        sid = f'synthetic-{number}'
        row = {
            'statement': {'action': 'meeting', 'subject': pair[0], 'object': pair[1],
                          'time': 'Tuesday', 'modality': 'reported_past', 'negation': False},
            'verification': {'verification_status': 'SINGLE_SOURCE_SUPPORTED',
                             'semantic_support_status': 'author_created_fixture'},
            'member_ids': [sid],
            'refs': [{'origin_id': source, 'relation': 'supports', 'evidence_id': sid+'-e',
                      'article_id': sid+'-a', 'source_url': f'https://example.invalid/{number}'}],
        }
        cards[sid] = render_card(row)
    ledger = []
    try:
        plan = openai_plan(OpenAI(api_key=key, max_retries=0, timeout=45), prompt, cards,
                           readiness(cards), external_allowed=True, ledger=ledger)
        news, validation = synthesize(
            {'event_id': 'synthetic-workshop', 'event_title': '가상 작업실 회동'},
            cards, plan, engine='A_openai_structured_planner',
        )
        return {'status': 'passed' if validation['rule_validation_passed'] else 'failed',
                'dataset': 'independently_authored_synthetic_only', 'ledger': ledger,
                'plan': plan.model_dump(), 'output': news.model_dump(), 'validation': validation,
                'elapsed_seconds': round(perf_counter()-start, 3)}
    except Exception as exc:
        return {'status': 'failed', 'dataset': 'independently_authored_synthetic_only',
                'error_type': type(exc).__name__, 'ledger': ledger,
                'elapsed_seconds': round(perf_counter()-start, 3)}


def generate_news(payload, cards, *, prompt='', client=None, local_generator=None,
                  ledger=None, display_permission='unknown'):
    """Entry point for a workflow node. External access also requires payload authorization."""
    if not cards:
        return synthesize(payload, cards, display_permission=display_permission)
    level = readiness(cards)
    constraints = payload.get('synthesis_constraints', {})
    display = 'allowed' if (
        display_permission == 'allowed' and constraints.get('public_display_permission') == 'allowed'
    ) else 'unknown'
    if client is not None and ledger is not None and constraints.get('external_LLM_transmission_allowed') is True:
        plan = openai_plan(client, prompt, cards, level, external_allowed=True, ledger=ledger)
        return synthesize(payload, cards, plan, engine='A_openai_structured_planner', display_permission=display)
    if local_generator is not None:
        plan = local_plan(local_generator, prompt, cards, level)
        return synthesize(payload, cards, plan, engine='B_local_structured_planner', display_permission=display)
    return synthesize(payload, cards, display_permission=display)
