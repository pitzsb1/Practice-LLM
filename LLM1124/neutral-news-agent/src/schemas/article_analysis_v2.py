"""V2 experiment schema; literal source support is not independent truth."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class EvidenceItemV2(BaseModel):
    model_config = ConfigDict(extra='forbid')
    statement: str = Field(max_length=260)
    statement_ko: str | None = Field(max_length=200)
    attributed_to: str | None
    evidence_urls: list[str] = Field(max_length=2)
    support_quote: str | None = Field(max_length=160)
    evidence_description: str = Field(max_length=180)
    evidence_status: Literal['unverified']


class AnalysisOutputV2(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str | None
    url: str | None
    published_at: str | None
    content_type: Literal['news', 'opinion', 'column', 'liveblog', 'homepage', 'pdf', 'blog', 'unknown']
    article_summary: str | None = Field(max_length=350)
    fact_candidates: list[EvidenceItemV2] = Field(max_length=2)
    claims: list[EvidenceItemV2] = Field(max_length=2)
    interpretations: list[EvidenceItemV2] = Field(max_length=1)
    uncertainty: list[str] = Field(max_length=5)
    limitations: list[str] = Field(max_length=6)
