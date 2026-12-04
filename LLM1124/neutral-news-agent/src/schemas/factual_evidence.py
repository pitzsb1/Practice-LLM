from typing import Literal
from pydantic import BaseModel,Field,model_validator

SourceType=Literal['Independent News Report','Wire Service Report','Government Statement','International Organization Report','Humanitarian Organization Report','Primary Document','Other']
class FactualEvidence(BaseModel):
    evidence_id:str
    event_id:str
    source_name:str
    source_type:SourceType
    source_country:str|None=None
    original_publisher:str
    document_title:str
    document_url:str
    published_at:str|None=None
    collected_at:str
    evidence_text:str|None=None
    evidence_scope:str='document_metadata_only'
    related_actors:list[str]=Field(default_factory=list)
    relevance_status:str='unverified'
    independence_status:str='unknown'
    origin_group:str|None=None
    processing_permission:str='unknown'
    storage_permission:str='unknown'
    external_api_permission:str='unknown'
    permission_evidence_url:str|None=None
    limitations:list[str]=Field(default_factory=list)
    @model_validator(mode='after')
    def text_permission(self):
        if self.evidence_text and(self.processing_permission!='allowed'or self.storage_permission!='allowed'):
            raise ValueError('Unknown content permission cannot persist evidence text')
        return self

class GroundedStatement(BaseModel):
    statement:str
    attributed_to:str|None=None
    evidence_ids:list[str]
    evidence_text:str
    support_status:str='literal_document_content_not_independent_truth'
    verified_fact:bool=False

class FactualExtraction(BaseModel):
    event_id:str
    status:str='insufficient_evidence'
    fact_candidates:list[GroundedStatement]=Field(default_factory=list)
    attributed_claims:list[GroundedStatement]=Field(default_factory=list)
    event_background:list[GroundedStatement]=Field(default_factory=list)
    event_timeline:list[GroundedStatement]=Field(default_factory=list)
    key_actors:list[str]=Field(default_factory=list)
    confirmed_document_contents:list[GroundedStatement]=Field(default_factory=list)
    conflicting_information:list[str]=Field(default_factory=list)
    uncertainty:list[str]=Field(default_factory=list)
    evidence_ids:list[str]=Field(default_factory=list)
