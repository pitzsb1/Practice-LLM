"""Join Phase 08 evidence to its reviewed relation and article permissions."""
from collections import defaultdict
from urllib.parse import urlsplit


BUCKETS = {
    'corroborated_information': 'CORROBORATED',
    'single_source_information': 'SINGLE_SOURCE_SUPPORTED',
    'attributed_claims': 'ATTRIBUTED_CLAIM',
    'conflicting_information': 'CONFLICTING',
    'insufficient_evidence_information': 'INSUFFICIENT_EVIDENCE',
    'unsupported_information': 'UNSUPPORTED',
}


def permitted(policy, field):
    return policy.get(field) == 'allowed' or (
        policy.get(field) == 'conditional'
        and policy.get('private_evaluation_conditions_satisfied') is True
    )


def select_evidence(payload, relations, policies):
    indexed = defaultdict(list)
    for relation in relations:
        indexed[relation['statement_id']].append(relation)
    selected, audit = [], []
    for bucket, status in BUCKETS.items():
        for row in payload.get(bucket, []):
            statement, verification = row['statement'], row['verification']
            sid = statement['statement_id']
            refs = []
            for ref in indexed[sid]:
                policy = policies.get(ref['article_id'], {})
                if (
                    ref['relation'] in ('supports', 'contradicts')
                    and ref['evidence_id'] in verification['evidence_ids']
                    and ref['context_reviewed'] and ref['source_metadata_verified']
                    and ref['origin_identity_confirmed']
                    and urlsplit(ref['source_url']).scheme in ('http', 'https')
                    and urlsplit(ref['source_url']).hostname
                    and permitted(policy, 'local_processing_permission')
                    and permitted(policy, 'derived_output_storage_permission')
                ):
                    refs.append(ref)
            supports = [r for r in refs if r['relation'] == 'supports']
            independent = {r['origin_id'] for r in supports if r['independent_origin_confirmed']}
            expected_origins = set(row.get('identified_supporting_origins', []))
            if expected_origins:
                supports = [r for r in supports if r['origin_id'] in expected_origins]
            origins = {r['origin_id'] for r in supports}
            reason = 'selected'
            if status in ('INSUFFICIENT_EVIDENCE', 'UNSUPPORTED'):
                reason = 'excluded_by_verification_status'
            elif verification['verification_status'] != status or verification['statement_id'] != sid:
                reason = 'verification_identity_mismatch'
            elif status == 'CORROBORATED' and (len(independent & origins) < 2 or any(r['relation'] == 'contradicts' for r in refs)):
                reason = 'independent_support_missing_or_contested'
            elif status == 'SINGLE_SOURCE_SUPPORTED' and len(origins) != 1:
                reason = 'single_identified_origin_required'
            elif status == 'ATTRIBUTED_CLAIM' and (not statement.get('attribution') or verification.get('attribution_status') in (None, 'unknown')):
                reason = 'speaker_unconfirmed'
            elif status == 'CONFLICTING' and not {r['origin_id'] for r in refs if r['relation'] == 'contradicts'} - origins:
                reason = 'opposing_source_missing'
            elif not supports or not statement.get('role_complete'):
                reason = 'reviewed_support_or_complete_roles_missing'
            audit.append({'statement_id': sid, 'status': status, 'decision': reason})
            if reason == 'selected':
                selected.append({
                    'statement': statement, 'verification': verification,
                    'cluster': row.get('statement_cluster_id'),
                    'refs': refs if status == 'CONFLICTING' else supports,
                })
    return selected, audit


def deduplicate(rows):
    groups = {}
    for row in rows:
        s, v = row['statement'], row['verification']
        participants = (s.get('subject'), s.get('object'))
        if s['action'] == 'meeting' and all(participants):
            participants = tuple(sorted(participants))
        key = (
            s['event_id'], v['verification_status'], participants, s['action'],
            s.get('time'), s.get('location'), s.get('modality'), s.get('negation'),
            s.get('attribution'), tuple(s.get('quantities', [])),
            tuple(sorted({(r['origin_id'], r['relation']) for r in row['refs']})),
        )
        if not all(participants):
            key += (s['statement_id'],)
        if key not in groups:
            groups[key] = dict(row, member_ids=[], cluster_ids=[], refs=[])
        group = groups[key]
        group['member_ids'].append(s['statement_id'])
        if row['cluster'] and row['cluster'] not in group['cluster_ids']:
            group['cluster_ids'].append(row['cluster'])
        group['refs'].extend(row['refs'])
    return list(groups.values())
