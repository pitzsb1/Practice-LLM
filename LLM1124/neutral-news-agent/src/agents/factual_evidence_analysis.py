import re
from schemas.factual_evidence import FactualExtraction,GroundedStatement

def extract_factual(event_id,evidence):
    usable=[e for e in evidence if e.event_id==event_id and e.relevance_status=='event_related_content_confirmed'and e.evidence_text and e.processing_permission=='allowed']
    result=FactualExtraction(event_id=event_id,evidence_ids=[e.evidence_id for e in usable],uncertainty=['No independent truth verification performed.'])
    for e in usable:
        for sentence in re.split(r'(?<=[.!?])\s+',e.evidence_text)[:10]:
            if not sentence.strip():continue
            statement=GroundedStatement(statement=sentence,attributed_to=e.original_publisher,evidence_ids=[e.evidence_id],evidence_text=sentence)
            result.confirmed_document_contents.append(statement)
            if e.source_type in('Government Statement','Primary Document'):result.attributed_claims.append(statement)
            elif re.search(r'\b(?:said|says|announced|claimed|according to)\b',sentence,re.I):
                statement.attributed_to=None
                result.attributed_claims.append(statement)
                result.uncertainty.append('Claim-language detected; speaker unresolved by local rule and left null.')
            else:result.fact_candidates.append(statement)
    result.status='content_candidates_extracted_unverified'if usable else'insufficient_evidence'
    if not usable:result.uncertainty.append('Only metadata or unrelated/permission-unknown content available; no factual narrative inferred.')
    return result

def validate_factual(extraction,evidence):
    known={e.evidence_id:e for e in evidence};rows=[]
    for statement in extraction.fact_candidates+extraction.attributed_claims+extraction.confirmed_document_contents:
        located=bool(statement.evidence_ids)and all(i in known and known[i].evidence_text and statement.evidence_text in known[i].evidence_text for i in statement.evidence_ids)
        rows.append({'event_id':extraction.event_id,'evidence_ids':statement.evidence_ids,'quote_located':bool(located),
            'detector_supported':bool(located)and statement.statement==statement.evidence_text,'semantic_support':'literal_document_contents_only_not_verified_truth'})
    return rows
