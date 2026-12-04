"""Latest-news metadata. Content permissions are independent of discovery."""
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Permission = Literal['allowed', 'restricted', 'unknown']


class NewsArticle(BaseModel):
    model_config = ConfigDict(extra='forbid')
    article_id: str
    source_id: str
    source_name: str
    source_country: str
    source_type: str
    title: str = Field(min_length=1)
    url: str
    canonical_url: str
    published_at: datetime | None
    collected_at: datetime
    language: str = 'en'
    description: str | None = None
    available_excerpt: str | None = None
    text_availability: str = 'title_only'
    evidence_scope: str = 'headline_metadata_only'
    date_verified: bool = False
    relevance_status: str = 'unverified'
    collection_method: str
    processing_permission: Permission = 'unknown'
    storage_permission: Permission = 'unknown'
    external_api_permission: Permission = 'unknown'
    permission_evidence_url: str | None = None
    wire_service: str | None = None
    duplicate_status: str = 'unique_url_unverified_syndication'
    date_basis: str | None = None
    timezone_basis: str | None = None
    canonical_basis: str = 'tracking_cleanup_only_not_publisher_canonical'
    article_type: str = 'unknown'
    metadata_scope: str = 'local_research_headline_link_date_not_redistribution_license'
    @model_validator(mode='after')
    def permission_boundary(self):
        if (self.description or self.available_excerpt) and self.storage_permission != 'allowed':
            raise ValueError('Description/excerpt storage requires reviewed scope-specific permission')
        if self.published_at and self.published_at.tzinfo is None:
            raise ValueError('Publication timestamp must have explicit timezone provenance')
        if self.collected_at.tzinfo is None:
            raise ValueError('Collection timestamp must be timezone aware')
        return self
