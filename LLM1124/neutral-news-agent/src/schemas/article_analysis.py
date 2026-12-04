"""Search-scoped analysis contracts: fact candidates are never verified facts."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    statement: str = Field(max_length=300)
    attributed_to: str | None
    evidence_urls: list[str] = Field(max_length=3)
    evidence_description: str = Field(max_length=220)
    evidence_status: Literal[
        'unverified', 'missing_evidence', 'unsupported_url', 'different_article_unverified',
        'url_grounded_support_unverified', 'citation_linked_support_unverified']


class AnalysisContent(BaseModel):
    """Required fields and explicit nulls also support strict Responses JSON Schema."""
    model_config = ConfigDict(extra='forbid')
    title: str | None
    url: str | None
    published_at: str | None
    content_type: Literal['news', 'opinion', 'column', 'liveblog', 'homepage', 'pdf', 'blog', 'unknown']
    evidence_scope: Literal['search_results_only', 'search_accessible_excerpt', 'insufficient_evidence']
    analysis_status: Literal['partial', 'insufficient_evidence']
    article_summary: str | None = Field(max_length=450)
    fact_candidates: list[EvidenceItem] = Field(max_length=3)
    claims: list[EvidenceItem] = Field(max_length=3)
    interpretations: list[EvidenceItem] = Field(max_length=2)
    key_actors: list[str] = Field(max_length=8)
    uncertainty: list[str] = Field(max_length=6)
    limitations: list[str] = Field(max_length=8)


class ArticleAnalysis(AnalysisContent):
    article_id: str
    event_id: str
    media_id: str
    media_name: str
    country: str
    validation: dict
    analyzed_at: str
    error: dict | None
