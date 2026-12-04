"""Collection contracts. Unknown source facts stay null; no LLM analysis."""
from datetime import date, datetime
from typing import Literal
import re

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_id: str = Field(pattern=r'^[A-Za-z0-9_-]+$')
    event_name: str
    start_date: date
    end_date: date
    relevance_groups: list[list[str]]
    model: str = 'gpt-5.4-mini'
    max_search_requests: int = Field(default=5, ge=0, le=5)
    max_candidates_per_media: int = Field(default=2, ge=1, le=2)
    min_body_words: int = Field(default=100, ge=1)
    http_timeout_seconds: float = Field(default=20, gt=0, le=60)
    minimum_request_interval_seconds: float = Field(default=1, ge=0)

    @model_validator(mode='after')
    def valid_period(self):
        if self.end_date < self.start_date or not self.relevance_groups or any(not g for g in self.relevance_groups):
            raise ValueError('Invalid event date range or relevance groups')
        return self


class Article(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_assignment=True)
    article_id: str
    event_id: str
    media_id: str
    media_name: str
    country: str
    title: str | None = None
    url: str
    published_at: str | None = None
    retrieved_at: datetime | None = None
    body_text: str | None = None
    word_count: int | None = Field(default=None, ge=0)
    extraction_status: str = 'not_attempted'
    content_type: Literal['news', 'unknown', 'opinion', 'column', 'analysis', 'homepage', 'pdf', 'liveblog', 'blog', 'video'] = 'unknown'
    search_query: str
    source_role: str
    error_message: str | None = None
    evidence_urls: list[str] = Field(default_factory=list)
    title_source: str | None = None
    search_reported_date: str | None = None
    publication_evidence: list[dict] = Field(default_factory=list)
    date_status: str = 'unverified'
    relevance_status: str = 'unverified'
    relevance_matches: list[list[str]] = Field(default_factory=list)
    relevance_basis: str | None = None
    content_type_evidence: list[str] = Field(default_factory=list)
    canonical_url: str | None = None
    final_url: str | None = None
    http_status: int | None = None
    robots: list[dict] = Field(default_factory=list)
    terms: dict = Field(default_factory=dict)
    storage_permission: str = 'unconfirmed'
    storage_permission_basis: str | None = None
    body_sha256: str | None = None
    extraction_attempted: bool = False
    extraction_succeeded: bool = False
    body_stored: bool = False
    author: str | None = None
    syndication_status: str = 'unverified'
    syndication_agency: str | None = None
    syndication_evidence: str | None = None
    duplicate_of: str | None = None
    selected: bool = False
    selection_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def no_unlicensed_body(self):
        if self.body_text is not None and (self.storage_permission != 'confirmed' or not self.storage_permission_basis):
            raise ValueError('Full-text persistence requires a reviewed permission basis')
        if self.published_at is not None:
            datetime.fromisoformat(self.published_at.replace('Z', '+00:00'))
        return self


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w]+(?:[’'-][\w]+)*\b", text, flags=re.UNICODE))
