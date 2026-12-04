"""Phase 09 contracts for generation, citations and app consumption."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class EditorialPlan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    headline_id: str
    body_ids: list[str]


class Citation(BaseModel):
    generated_sentence_id: str
    generated_sentence: str
    supporting_statement_ids: list[str]
    supporting_evidence_ids: list[str]
    source_article_ids: list[str]
    source_urls: list[str]
    source_origin: list[str]
    verification_status: str
    semantic_support_status: str
    attribution_required: bool
    attribution_preserved: bool


class NeutralNews(BaseModel):
    event_id: str
    event_title: str
    generated_at: str
    article_count: int
    media_count: int
    country_count: int
    confirmed_independent_origin_count: int
    generation_level: Literal[0, 1, 2, 3]
    neutral_title: str | None
    neutral_brief: str | None
    neutral_news_body: str | None
    corroborated_information: list[str]
    single_source_information: list[str]
    attributed_claims: list[str]
    conflicting_information: list[str]
    media_comparison: list[dict]
    media_framing_comparison: list[dict]
    source_list: list[dict]
    citations: list[Citation]
    uncertainty: list[str]
    verification_limitations: list[str]
    limitations: list[str]
    verification_summary: dict[str, int]
    generation_engine: str
    generation_status: str
    validation_status: str
    display_permission: str
