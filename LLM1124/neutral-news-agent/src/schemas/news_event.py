"""Candidate event clusters; country diversity does not verify facts."""
from pydantic import BaseModel, Field


class NewsEvent(BaseModel):
    event_id: str
    representative_title: str
    event_date: str
    article_ids: list[str]
    article_count: int
    source_count: int
    country_count: int
    independent_source_count: int | None = None
    independence_status: str = 'unknown'
    known_wire_origin_count: int = 0
    source_countries: list[str]
    similarity_score: float = Field(ge=0, le=1)
    clustering_method: str
    clustering_confidence: str
    evidence_availability: str = 'headline_metadata_only'
    analysis_ready: bool = False
    tier: str = 'C'
    review_status: str = 'machine_candidate_not_human_validated'
    event_date_basis: str = 'earliest_publication_date_not_occurrence_confirmation'
