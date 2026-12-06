"""Response schemas for the public API (CLAUDE.md §12.7).

These whitelist the fields shown publicly; staff-only fields (appraisal and
archivist notes, review and LLM data, donor agreements, inbox state) are
never serialized.
"""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class _Public(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PublicDocumentSummary(_Public):
    id: int
    accession_number: str | None = None
    title: str
    public_title: str | None = None
    date_display: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    geo_latitude: float | None = None
    geo_longitude: float | None = None
    geo_location_name: str | None = None


class PublicDocument(PublicDocumentSummary):
    arrangement_node_id: int | None = None
    reference_code: str | None = None
    level_of_description: str | None = None
    extent: str | None = None
    creator_id: int | None = None
    administrative_history: str | None = None
    archival_history: str | None = None
    scope_and_content: str | None = None
    accruals: str | None = None
    system_of_arrangement: str | None = None
    access_conditions: str | None = None
    reproduction_conditions: str | None = None
    language_of_material: str | None = None
    physical_characteristics: str | None = None
    finding_aids: str | None = None
    location_of_originals: str | None = None
    location_of_copies: str | None = None
    related_units: str | None = None
    publication_note: str | None = None
    general_note: str | None = None
    copyright_status: str | None = None
    rights_holder: str | None = None
    rights_note: str | None = None
    document_type_id: int | None = None
    ark_id: str | None = None


class PublicDocumentPage(BaseModel):
    id: int
    document_file_id: int
    page_number: int
    is_public: bool
    ocr_text: str | None = None
    thumbnail_path: str | None = None


class PublicAuthority(_Public):
    id: int
    entity_type: str
    authorized_name: str
    variant_names: str | None = None
    dates: str | None = None
    biographical_history: str | None = None
    administrative_history: str | None = None
    wikidata_qid: str | None = None


class PublicAuthorityDetail(BaseModel):
    authority: PublicAuthority
    documents: list[PublicDocumentSummary]


class PublicCollection(_Public):
    id: int
    parent_id: int | None = None
    level_type: str
    title: str
    identifier: str | None = None
    description: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    sort_order: int = 0


class PublicCollectionDetail(BaseModel):
    collection: PublicCollection
    children: list[PublicCollection]
    documents: list[PublicDocumentSummary]


class PublicLocation(_Public):
    id: int
    authorized_name: str
    variant_names: str | None = None
    geo_latitude: float | None = None
    geo_longitude: float | None = None
    date_established: date | None = None
    date_ceased: date | None = None
    public_description: str | None = None
    wikidata_qid: str | None = None


class PublicEvent(_Public):
    id: int
    title: str
    event_type_id: int
    date_display: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    primary_location_id: int | None = None
    public_description: str | None = None


class PublicLocationDetail(BaseModel):
    location: PublicLocation
    documents: list[PublicDocumentSummary]
    events: list[PublicEvent]


class PublicEventDetail(BaseModel):
    event: PublicEvent
    documents: list[PublicDocumentSummary]
    authorities: list[PublicAuthority]
    locations: list[PublicLocation]


class PublicStaticPage(_Public):
    id: int
    title: str
    slug: str
    body_html: str
    show_in_navigation: bool = True
    sort_order: int = 0


class PublicExhibition(_Public):
    id: int
    title: str
    slug: str
    subtitle: str | None = None
    description: str | None = None
    credits: str | None = None
    cover_image_path: str | None = None
    header_image_path: str | None = None
    accent_color: str | None = None
    show_summary_page: bool = True
    published_at: datetime | None = None


class PublicExhibitionPage(_Public):
    id: int
    parent_page_id: int | None = None
    title: str
    slug: str
    menu_title: str | None = None
    sort_order: int = 0


class PublicBlock(BaseModel):
    id: int
    block_type: str
    layout: str
    sort_order: int
    content: dict[str, Any]
    documents: list[PublicDocumentSummary]


class PublicFile(_Public):
    id: int
    filename: str
    mime_type: str | None = None
    page_count: int = 1
    sort_order: int = 0


class PublicDocumentDetail(PublicDocument):
    has_content_advisory: bool = False
    content_advisory_note: str | None = None
    creator: PublicAuthority | None = None
    files: list[PublicFile] = []


class PublicExhibitionDetail(PublicExhibition):
    pages: list[PublicExhibitionPage]


class PublicExhibitionPageDetail(PublicExhibitionPage):
    exhibition: PublicExhibition
    blocks: list[PublicBlock]
