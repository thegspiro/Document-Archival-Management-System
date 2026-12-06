"""Public API router — all unauthenticated endpoints for the exhibition site.

No authentication is required. Only records with is_public=TRUE and valid
embargo dates are returned. Annotations are never exposed on these routes.
"""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas.common import PaginatedResponse
from app.schemas.public import (
    PublicAuthorityDetail,
    PublicCollection,
    PublicCollectionDetail,
    PublicDocumentDetail,
    PublicDocumentPage,
    PublicDocumentSummary,
    PublicEvent,
    PublicEventDetail,
    PublicExhibition,
    PublicExhibitionDetail,
    PublicExhibitionPageDetail,
    PublicLocation,
    PublicLocationDetail,
    PublicStaticPage,
)
from app.services.public_service import PublicService

# Archived files of other types (HTML, SVG, scripts) are always downloaded, never
# rendered on the application origin.
INLINE_SAFE_MEDIA_TYPES = frozenset(
    {"application/pdf", "image/jpeg", "image/png", "image/gif", "image/tiff", "image/webp"}
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Exhibitions
# ---------------------------------------------------------------------------


@router.get("/exhibitions", response_model=list[PublicExhibition])
async def list_public_exhibitions(
    db: AsyncSession = Depends(get_db),
) -> Any:
    """List all published exhibitions."""

    return await PublicService.list_exhibitions(db)


@router.get("/exhibitions/{slug}", response_model=PublicExhibitionDetail)
async def get_public_exhibition(
    slug: str,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a published exhibition by slug, including page tree."""

    return await PublicService.get_exhibition_by_slug(db, slug)


@router.get("/exhibitions/{slug}/pages/{page_slug}", response_model=PublicExhibitionPageDetail)
async def get_public_exhibition_page(
    slug: str,
    page_slug: str,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a single exhibition page with its resolved blocks."""

    return await PublicService.get_exhibition_page(db, slug, page_slug)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


@router.get("/documents/{document_id}", response_model=PublicDocumentDetail)
async def get_public_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a public document with full metadata for display."""

    return await PublicService.get_document(db, document_id)


@router.get("/documents/{document_id}/files/{file_id}")
async def serve_public_file(
    document_id: int,
    file_id: int,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Serve a public document file."""

    path, media_type, filename = await PublicService.get_document_file(db, document_id, file_id)
    inline = media_type in INLINE_SAFE_MEDIA_TYPES
    return FileResponse(
        path,
        media_type=media_type if inline else "application/octet-stream",
        filename=filename,
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"},
    )


@router.get("/documents/{document_id}/pages", response_model=list[PublicDocumentPage])
async def list_public_document_pages(
    document_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """List public pages of a document (non-public pages show only page number)."""

    return await PublicService.list_document_pages(db, document_id)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


@router.get("/search", response_model=PaginatedResponse[PublicDocumentSummary])
async def public_search(
    q: str | None = Query(None),
    document_type: str | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    creator_id: int | None = Query(None),
    language: str | None = Query(None),
    term_ids: list[int] | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Search public documents with full-text query and faceted filters."""

    return await PublicService.search(
        db,
        q=q,
        document_type=document_type,
        date_from=date_from,
        date_to=date_to,
        creator_id=creator_id,
        language=language,
        term_ids=term_ids,
        page=page,
        per_page=per_page,
    )


# ---------------------------------------------------------------------------
# Authority records
# ---------------------------------------------------------------------------


@router.get("/authority/{authority_id}", response_model=PublicAuthorityDetail)
async def get_public_authority(
    authority_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a public authority record with linked documents."""

    return await PublicService.get_authority(db, authority_id)


# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------


@router.get("/collections", response_model=list[PublicCollection])
async def list_public_collections(
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Browse public arrangement nodes at the fonds/series level."""

    return await PublicService.list_collections(db)


@router.get("/collections/{node_id}", response_model=PublicCollectionDetail)
async def get_public_collection(
    node_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a public collection detail with document grid."""

    return await PublicService.get_collection(db, node_id)


# ---------------------------------------------------------------------------
# Static narrative pages
# ---------------------------------------------------------------------------


@router.get("/pages", response_model=list[PublicStaticPage])
async def list_public_pages(
    db: AsyncSession = Depends(get_db),
) -> Any:
    """List published static narrative pages."""

    return await PublicService.list_static_pages(db)


@router.get("/pages/{slug}", response_model=PublicStaticPage)
async def get_public_page(
    slug: str,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a static narrative page by slug."""

    return await PublicService.get_static_page(db, slug)


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------


@router.get("/locations", response_model=list[PublicLocation])
async def list_public_locations(
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Browse public locations."""

    return await PublicService.list_locations(db)


@router.get("/locations/{location_id}", response_model=PublicLocationDetail)
async def get_public_location(
    location_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a public location with linked documents and events."""

    return await PublicService.get_location(db, location_id)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


@router.get("/events", response_model=list[PublicEvent])
async def list_public_events(
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Browse public events."""

    return await PublicService.list_events(db)


@router.get("/events/{event_id}", response_model=PublicEventDetail)
async def get_public_event(
    event_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Retrieve a public event with linked documents, people, and places."""

    return await PublicService.get_event(db, event_id)


# ---------------------------------------------------------------------------
# Map items (for dynamic map blocks)
# ---------------------------------------------------------------------------


@router.get("/map-items", response_model=list[PublicDocumentSummary])
async def get_map_items(
    term_ids: list[int] | None = Query(None),
    node_id: int | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return geolocated public documents for map block rendering."""

    return await PublicService.get_map_items(
        db,
        term_ids=term_ids,
        node_id=node_id,
        date_from=date_from,
        date_to=date_to,
    )
