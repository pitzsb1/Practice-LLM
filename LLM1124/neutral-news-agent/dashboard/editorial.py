"""Read reviewed editorial dispatches without exposing supplier payloads."""
from datetime import date

from dashboard.data_loader import ROOT, read, obj, records
from dashboard.permissions import reviewed_fields, safe_url


def dispatches(path=None):
    payload = read(path or ROOT / 'configs/editorial_dispatches.json', [])
    stories = []
    for row in records(payload):
        approved = reviewed_fields(row, 'original_editorial', (
            'event_id', 'event_date', 'neutral_title', 'overview', 'neutral_brief',
            'generation_level', 'verification_limitations', 'brief_method', 'reviewed_on', 'region',
        ))
        level = approved.get('generation_level')
        if (not approved.get('event_id') or not approved.get('neutral_title')
                or not approved.get('overview') or type(level) is not int or level not in (0, 1)):
            continue
        try:
            published = date.fromisoformat(approved['event_date'])
            reviewed = date.fromisoformat(approved['reviewed_on'])
            before_review = published <= reviewed
        except (KeyError, TypeError, ValueError):
            continue
        if not before_review:
            continue
        references = []
        for ref in records(row.get('sources')):
            item = reviewed_fields(ref, 'direct_reference', (
                'url', 'name', 'country', 'date', 'kind', 'scope', 'origin', 'emphasis', 'terms_url', 'credit', 'supports_brief',
            ))
            url = safe_url(item.get('url'))
            terms_url = safe_url(item.get('terms_url'))
            if url and terms_url and item.get('name') and item.get('kind') in ('official', 'press'):
                item['terms_url'] = terms_url
                references.append(item)
        if not references:
            continue
        brief_sources = [ref for ref in references if ref.get('supports_brief') is True]
        if level and (len(brief_sources) != 1 or not approved.get('neutral_brief')):
            level = approved['generation_level'] = 0
            approved['verification_limitations'] = [
                *(approved.get('verification_limitations') or []),
                '브리핑과 귀속 근거의 표시 조건을 확인하지 못했습니다.',
            ]
        press = [ref for ref in references if ref['kind'] == 'press']
        approved.update(
            sources=references, editorial=True, article_count=len(press),
            media_count=len({ref['name'] for ref in press}),
            country_count=len({ref['country'] for ref in press if ref.get('country')}),
            confirmed_independent_origin_count=0,
        )
        if not level:
            approved.pop('neutral_brief', None)
        stories.append(approved)
    return sorted(stories, key=lambda item: item['event_date'], reverse=True)


def selected(stories, event_id):
    return next((row for row in stories if row.get('editorial') and row['event_id'] == event_id), None)


def live_report(session_result, root=ROOT):
    summary = obj(obj(session_result).get('summary'))
    if summary.get('execution_mode') == 'live' and 'discovery_events' in summary:
        return {'events': summary['discovery_events'], 'run_id': summary.get('run_id'),
                'completed_at': summary.get('completed_at'), 'status': summary.get('execution_status'),
                'generation_level': summary.get('generation_level')}
    return obj(read(root / 'outputs/logs/phase12_1_live.json', {}))
