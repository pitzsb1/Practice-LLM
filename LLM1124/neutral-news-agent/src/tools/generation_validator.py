"""Fail closed on unauthorized editorial choices and changed rendered sentences."""
from schemas.neutral_news import EditorialPlan


def validate_plan(plan: EditorialPlan, cards, limit):
    ids = plan.body_ids
    if not ids or len(ids) > limit or len(ids) != len(set(ids)):
        raise ValueError('invalid_body_length_or_duplicate')
    if any(i not in cards for i in ids) or plan.headline_id not in ids:
        raise ValueError('unknown_evidence_or_headline_body_mismatch')


def validate_output(news, plan, cards):
    expected = {'title': cards[plan.headline_id]['title']}
    expected.update({f'body-{i}': cards[sid]['body'] for i, sid in enumerate(plan.body_ids, 1)})
    actual = {'title': news.neutral_title}
    body = news.neutral_news_body or news.neutral_brief or ''
    lines = body.splitlines()
    actual.update({f'body-{i}': line for i, line in enumerate(lines, 1)})
    citations = {c.generated_sentence_id: c for c in news.citations}
    ids = {'title': plan.headline_id}
    ids.update({f'body-{i}': sid for i, sid in enumerate(plan.body_ids, 1)})
    checks = {}
    for key, sentence in expected.items():
        card = cards[ids[key]]
        cite = citations.get(key)
        checks[key] = bool(
            cite and actual.get(key) == sentence == cite.generated_sentence
            and cite.supporting_evidence_ids == card['citation']['supporting_evidence_ids']
            and cite.supporting_statement_ids == card['citation']['supporting_statement_ids']
            and cite.source_urls == card['citation']['source_urls']
            and cite.source_article_ids == card['citation']['source_article_ids']
            and cite.source_origin == card['citation']['source_origin']
            and (not cite.attribution_required or cite.attribution_preserved)
        )
    passed = (
        all(checks.values()) and actual == expected and set(citations) == set(expected)
        and len(news.citations) == len(expected)
        and news.neutral_brief == '\n'.join(lines[:2])
    )
    return {
        'rule_validation_passed': passed, 'sentence_checks': checks,
        'semantic_validation': 'not_independently_assessed',
        'input_only_renderer': True,
        'checked_dimensions': ['actors', 'event', 'dates', 'quantities', 'modality',
                               'negation', 'attribution', 'uncertainty', 'evidence', 'headline_body_agreement'],
    }
