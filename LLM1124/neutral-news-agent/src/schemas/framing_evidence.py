from typing import Literal
from pydantic import BaseModel,Field,model_validator

Permission=Literal['allowed','restricted','unknown']

class FramingEvidenceItem(BaseModel):
    evidence_id:str
    text_type:str
    text:str
    source_url:str
    extraction_method:str
    source_fields:list[str]=Field(default_factory=list)
    processing_permission:Permission='unknown'
    storage_permission:Permission='unknown'
    external_api_permission:Permission='unknown'
    permission_evidence_url:str|None=None
    permission_basis:str
    @model_validator(mode='after')
    def authorized(self):
        if self.processing_permission!='allowed' or self.storage_permission!='allowed':
            raise ValueError('Persisted text requires scoped local processing/storage authorization')
        return self

class FramingEvidence(BaseModel):
    article_id:str
    event_id:str|None=None
    source_id:str
    source_name:str
    source_country:str
    source_type:str
    published_at:str|None=None
    canonical_url:str
    headline:str|None=None
    subheadline:str|None=None
    section_headings:list[str]=Field(default_factory=list)
    lead_paragraph:str|None=None
    rss_description:str|None=None
    available_excerpt:str|None=None
    extraction_method:list[str]=Field(default_factory=list)
    evidence_items:list[FramingEvidenceItem]=Field(default_factory=list)
    evidence_scope:Literal['A1','A2','A3','skipped']='skipped'
    processing_permission:Permission='unknown'
    storage_permission:Permission='unknown'
    external_api_permission:Permission='unknown'
    permission_evidence_url:str|None=None
    wire_service:str|None=None
    limitations:list[str]=Field(default_factory=list)
    @model_validator(mode='after')
    def scope_boundary(self):
        if self.evidence_scope=='A3'and not any(i.text_type=='full_article'for i in self.evidence_items):
            raise ValueError('A3 requires actual authorized full-article evidence')
        return self
