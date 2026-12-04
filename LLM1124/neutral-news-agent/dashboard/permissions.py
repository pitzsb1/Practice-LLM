"""Server-side display filters, shared by archived and newly produced results."""
from urllib.parse import urlsplit


def allowed(row, research=False):
    if not isinstance(row, dict):
        return False
    if row.get('display_permission') in ('denied', 'prohibited', 'restricted') or row.get('synthetic') is True:
        return False
    if row.get('execution_mode') == 'synthetic':
        return False
    return row.get('display_permission') == 'allowed' or (
        research and row.get('research_display_permission') == 'allowed'
    )


def safe_url(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme == 'https' and url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        pass
    return None


def brief_projection(row):
    """Drop extra pipeline fields, original material and unapproved link schemes."""
    result = {k: row.get(k) for k in (
        'event_id','generated_at','event_date','event_title','generation_level','article_count','media_count',
        'country_count','confirmed_independent_origin_count','neutral_title','neutral_brief','neutral_news_body',
        'verification_summary','verification_limitations','corroborated_information','single_source_information',
        'attributed_claims','conflicting_information','display_permission',
    )}
    result['citations'] = [
        {k: c.get(k) for k in ('generated_sentence_id','generated_sentence','supporting_statement_ids',
         'supporting_evidence_ids','source_article_ids','source_origin','verification_status','semantic_support_status')}
        | {'source_urls':[u for x in c.get('source_urls',[]) if (u:=safe_url(x))]}
        for c in row.get('citations',[]) if isinstance(c,dict)
    ]
    return result


def reviewed_fields(row, basis, keys):
    """Project fields approved individually for the specified provenance."""
    if not isinstance(row, dict) or row.get('provenance') != basis:
        return {}
    if row.get('display_permission') in ('denied', 'prohibited', 'restricted'):
        return {}
    if row.get('synthetic') or row.get('execution_mode') == 'synthetic':
        return {}
    policy = row.get('field_permissions')
    if not isinstance(policy, dict):
        return {}
    fields = {'article_body', 'body_text', 'provider_headline', 'provider_excerpt'}
    return {key: row[key] for key in keys if key in row and key not in fields
            and policy.get(key) == 'allowed'}
