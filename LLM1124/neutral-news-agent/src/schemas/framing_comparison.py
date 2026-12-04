"""Phase 07 interchangeable engines; pointers are not persisted source quotations."""
from typing import Literal
from pydantic import BaseModel,Field,ConfigDict

class EvidencePointer(BaseModel):
    evidence_id:str
    article_id:str
    source_url:str
    sentence_index:int
    start_char:int
    end_char:int
    span_located:bool
    semantic_support_status:str='unverified_rule_candidate'
    evidence_scope:str='available_body_extent_unverified'
    retrieved_at:str
    source_text_stored:bool=False

class StructuredStatement(BaseModel):
    model_config=ConfigDict(extra='forbid')
    statement_id:str
    article_id:str
    event_id:str
    statement:str
    statement_type:Literal['fact_candidate','claim','interpretation']
    attributed_to:str|None
    source_url:str
    evidence_id:str
    evidence_scope:str
    extraction_method:str
    evidence_support_status:str
    uncertainty:list[str]=Field(default_factory=list)
    limitations:list[str]=Field(default_factory=list)
    proposition_key:str
    evidence_locator:EvidencePointer

class ArticleComparisonAnalysis(BaseModel):
    model_config=ConfigDict(extra='forbid')
    article_id:str
    event_id:str
    source_name:str
    source_country:str|None
    title:str
    source_url:str
    analysis_engine:Literal['A_openai_structured','B_local_rules','C_restricted']
    analysis_status:str
    analysis_scope:str
    core_event:str|None=None
    main_actors:list[str]=Field(default_factory=list)
    background:list[dict]=Field(default_factory=list)
    core_actions:list[dict]=Field(default_factory=list)
    action_state:str='unclear'
    emphasis:list[str]=Field(default_factory=list)
    responsibility_attribution:list[dict]=Field(default_factory=list)
    evaluative_expressions:list[dict]=Field(default_factory=list)
    emotional_expressions:list[dict]=Field(default_factory=list)
    uncertainty_expressions:list[dict]=Field(default_factory=list)
    quotation_subjects:list[str]=Field(default_factory=list)
    cause_explanations:list[dict]=Field(default_factory=list)
    consequence_explanations:list[dict]=Field(default_factory=list)
    framing_types:list[str]=Field(default_factory=list)
    frame_signal_counts:dict[str,int]=Field(default_factory=dict)
    evidence:list[EvidencePointer]=Field(default_factory=list)
    statements:list[StructuredStatement]=Field(default_factory=list)
    limitations:list[str]=Field(default_factory=list)
