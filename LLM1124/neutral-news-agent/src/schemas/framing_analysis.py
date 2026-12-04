from typing import Literal
from pydantic import BaseModel,Field

class FramingObservation(BaseModel):
    category:str
    statement:str
    interpretation:str
    evidence_id:str
    evidence_text:str
    rule_id:str
    support_status:str='literal_span_with_rule_interpretation_not_semantic_verification'

class FramingAnalysis(BaseModel):
    article_id:str
    event_id:str|None
    source_name:str
    source_country:str
    evidence_scope:str
    analysis_status:Literal['completed_local_rules','completed_llm_unreviewed','skipped']
    method:str
    observations:list[FramingObservation]=Field(default_factory=list)
    framing_types:list[str]=Field(default_factory=list)
    action_status:str='unclear'
    missing_dimensions:list[str]=Field(default_factory=list)
    limitations:list[str]=Field(default_factory=list)
    full_article_analysis:bool=False
