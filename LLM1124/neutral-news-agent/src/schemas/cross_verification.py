"""Cross-verification records distinguish retrieval, support and independent corroboration."""
from typing import Literal
from pydantic import BaseModel,Field,ConfigDict

VerificationStatus=Literal['CORROBORATED','SINGLE_SOURCE_SUPPORTED','ATTRIBUTED_CLAIM','CONFLICTING','INSUFFICIENT_EVIDENCE','UNSUPPORTED']
Relation=Literal['supports','contradicts','partially_supports','unrelated','uncertain']

class NormalizedStatement(BaseModel):
    model_config=ConfigDict(extra='forbid')
    statement_id:str
    parent_statement_id:str
    event_id:str
    statement_type:str
    subject:str|None=None
    subject_candidates:list[str]=Field(default_factory=list)
    action:str
    object:str|None=None
    location:str|None=None
    location_candidates:list[str]=Field(default_factory=list)
    time:str|None=None
    time_candidates:list[str]=Field(default_factory=list)
    modality:str='unresolved'
    negation:bool|None=None
    attribution:str|None=None
    quantities:list[str]=Field(default_factory=list)
    source_article_ids:list[str]
    evidence_scope:str
    prior_evidence_id:str
    original_locator:dict
    extraction_status:str='coarse_parent_pattern_not_complete_proposition'
    role_complete:bool=False
    source_version_status:str='unverified'
    private_evaluation_only:bool=True
    limitations:list[str]=Field(default_factory=list)

class EvidenceRelation(BaseModel):
    statement_id:str
    article_id:str
    evidence_id:str
    source_url:str
    origin_id:str
    origin_identity_confirmed:bool
    independent_origin_confirmed:bool=False
    relation:Relation
    engine:str='local_tuple_rules+MiniLM_TFIDF_retrieval_not_NLI'
    semantic_support_status:str
    retrieval_similarity:float
    tfidf_similarity:float
    checks:dict
    sentence_index:int
    start_char:int
    end_char:int
    context_sentence_indices:list[int]
    evidence_scope:str='available_body_extent_unverified'
    source_text_stored:bool=False
    reason:str
    context_reviewed:bool=False
    source_metadata_verified:bool=False

class VerificationResult(BaseModel):
    statement_id:str
    event_id:str
    supporting_article_count:int
    supporting_origin_count:int
    confirmed_independent_origin_count:int
    unknown_origin_count:int
    contradicting_origin_count:int
    semantic_support_status:str
    attribution_status:str
    evidence_scope:str
    evidence_completeness:str
    verification_status:VerificationStatus
    verification_reason:str
    evidence_ids:list[str]=Field(default_factory=list)
    limitations:list[str]=Field(default_factory=list)
