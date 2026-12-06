"""Authority records router — CRUD for persons, organizations, and families.

Also handles document links, authority-to-authority relationships, events,
Wikidata integration, and NER suggestions.
"""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_user, require_role
from app.models.user import User
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.document import DocumentResponse
from app.schemas.links import LinkedDocument, LinkedEvent
from app.services.authority_service import AuthorityService
from app.services.ner_service import NerService
from app.services.wikidata_service import WikidataService

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class AuthorityCreate(BaseModel):
    entity_type: str = Field(description="person | organization | family")
    authorized_name: str = Field(min_length=1, max_length=500)
    variant_names: str | None = None
    dates: str | None = None
    biographical_history: str | None = None
    administrative_history: str | None = None
    identifier: str | None = None
    sources: str | None = None
    notes: str | None = None
    is_public: bool = False


class AuthorityUpdate(BaseModel):
    entity_type: str | None = None
    authorized_name: str | None = None
    variant_names: str | None = None
    dates: str | None = None
    biographical_history: str | None = None
    administrative_history: str | None = None
    identifier: str | None = None
    sources: str | None = None
    notes: str | None = None
    is_public: bool | None = None


class AuthorityOut(BaseModel):
    id: int
    entity_type: str
    authorized_name: str
    variant_names: str | None = None
    dates: str | None = None
    biographical_history: str | None = None
    administrative_history: str | None = None
    identifier: str | None = None
    sources: str | None = None
    notes: str | None = None
    is_public: bool = False
    wikidata_qid: str | None = None
    created_by_ner: bool = False

    class Config:
        from_attributes = True


class AuthorityRelationshipCreate(BaseModel):
    target_authority_id: int
    relationship_type_id: int
    date_start: date | None = None
    date_end: date | None = None
    notes: str | None = None


class AuthorityRelationshipOut(BaseModel):
    id: int
    source_authority_id: int
    target_authority_id: int
    relationship_type_id: int
    date_start: date | None = None
    date_end: date | None = None
    notes: str | None = None

    class Config:
        from_attributes = True


class WikidataLinkRequest(BaseModel):
    qid: str = Field(
        pattern=r"^Q[1-9][0-9]*$", description="Wikidata Q identifier, e.g. Q42"
    )


class NerSuggestionOut(BaseModel):
    id: int
    entity_type: str
    authorized_name: str
    created_by_ner: bool = True

    class Config:
        from_attributes = True


class DocumentAuthorityLinkOut(BaseModel):
    id: int
    document_id: int
    authority_id: int
    role_id: int
    notes: str | None = None
    document: LinkedDocument

    class Config:
        from_attributes = True


class EventAuthorityLinkOut(BaseModel):
    id: int
    event_id: int
    authority_id: int
    role_id: int
    notes: str | None = None
    event: LinkedEvent

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# NER suggestions (declared before /{authority_id} so the path is not shadowed)
# ---------------------------------------------------------------------------


@router.get("/ner-suggestions", response_model=PaginatedResponse[NerSuggestionOut])
async def list_ner_suggestions(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist",
    )),
) -> Any:
    """List authority records created by NER that are pending review."""
    return await NerService.list_suggestions(db, page=page, per_page=per_page)


@router.post("/ner-suggestions/{suggestion_id}/accept", response_model=MessageResponse)
async def accept_ner_suggestion(
    suggestion_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist",
    )),
) -> MessageResponse:
    """Accept a NER-suggested authority record, marking it as reviewed."""
    await NerService.accept_suggestion(
        db, suggestion_id=suggestion_id, acting_user_id=current_user.id
    )
    return MessageResponse(detail="NER suggestion accepted")


@router.post("/ner-suggestions/{suggestion_id}/reject", response_model=MessageResponse)
async def reject_ner_suggestion(
    suggestion_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist",
    )),
) -> MessageResponse:
    """Reject and remove a NER-suggested authority record."""
    await NerService.reject_suggestion(
        db, suggestion_id=suggestion_id, acting_user_id=current_user.id
    )
    return MessageResponse(detail="NER suggestion rejected")


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.get("", response_model=PaginatedResponse[AuthorityOut])
async def list_authority_records(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    entity_type: str | None = Query(None, description="person|organization|family"),
    q: str | None = Query(None, description="Name search"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List authority records with pagination and optional filters."""
    return await AuthorityService.list_records(
        db, page=page, per_page=per_page, entity_type=entity_type, q=q,
    )


@router.post("", response_model=AuthorityOut, status_code=status.HTTP_201_CREATED)
async def create_authority_record(
    body: AuthorityCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Create a new authority record."""
    return await AuthorityService.create(
        db, data=body.model_dump(), created_by=current_user.id
    )


@router.get("/{authority_id}", response_model=AuthorityOut)
async def get_authority_record(
    authority_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Retrieve a single authority record by ID."""
    return await AuthorityService.get(db, record_id=authority_id)


@router.patch("/{authority_id}", response_model=AuthorityOut)
async def update_authority_record(
    authority_id: int,
    body: AuthorityUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Update an authority record."""
    return await AuthorityService.update(
        db,
        record_id=authority_id,
        data=body.model_dump(exclude_unset=True),
        acting_user_id=current_user.id,
    )


@router.delete("/{authority_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_authority_record(
    authority_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin", "admin")),
) -> None:
    """Delete an authority record."""
    await AuthorityService.delete(db, record_id=authority_id, acting_user_id=current_user.id)


# ---------------------------------------------------------------------------
# Documents linked to authority
# ---------------------------------------------------------------------------


@router.get("/{authority_id}/documents", response_model=PaginatedResponse[DocumentResponse])
async def list_authority_documents(
    authority_id: int,
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List documents where this authority record is the ISAD(G) creator."""
    await AuthorityService.get(db, record_id=authority_id)
    return await AuthorityService.get_documents(
        db, record_id=authority_id, page=page, per_page=per_page, viewer=current_user,
    )


@router.get(
    "/{authority_id}/document-links",
    response_model=PaginatedResponse[DocumentAuthorityLinkOut],
)
async def list_authority_document_links(
    authority_id: int,
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List all document links for this authority (any role)."""
    await AuthorityService.get(db, record_id=authority_id)
    return await AuthorityService.get_document_links(
        db, record_id=authority_id, page=page, per_page=per_page, viewer=current_user,
    )


# ---------------------------------------------------------------------------
# Authority-to-authority relationships
# ---------------------------------------------------------------------------


@router.get(
    "/{authority_id}/relationships",
    response_model=list[AuthorityRelationshipOut],
)
async def list_authority_relationships(
    authority_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List relationships to/from this authority record."""
    await AuthorityService.get(db, record_id=authority_id)
    return await AuthorityService.get_relationships(db, record_id=authority_id)


@router.post(
    "/{authority_id}/relationships",
    response_model=AuthorityRelationshipOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_authority_relationship(
    authority_id: int,
    body: AuthorityRelationshipCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Create a relationship between two authority records."""
    await AuthorityService.get(db, record_id=authority_id)
    await AuthorityService.get(db, record_id=body.target_authority_id)
    return await AuthorityService.add_relationship(
        db,
        source_id=authority_id,
        target_id=body.target_authority_id,
        relationship_type_id=body.relationship_type_id,
        date_start=body.date_start,
        date_end=body.date_end,
        notes=body.notes,
        created_by=current_user.id,
    )


@router.delete(
    "/{authority_id}/relationships/{rel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_authority_relationship(
    authority_id: int,
    rel_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> None:
    """Remove an authority-to-authority relationship."""
    await AuthorityService.delete_relationship(
        db, relationship_id=rel_id, record_id=authority_id, acting_user_id=current_user.id
    )


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


@router.get("/{authority_id}/events", response_model=list[EventAuthorityLinkOut])
async def list_authority_events(
    authority_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List events linked to this authority record."""
    await AuthorityService.get(db, record_id=authority_id)
    return await AuthorityService.get_events(db, record_id=authority_id)


# ---------------------------------------------------------------------------
# Wikidata
# ---------------------------------------------------------------------------


@router.get("/{authority_id}/wikidata")
async def get_wikidata_enrichment(
    authority_id: int,
    refresh: bool = Query(False, description="Bypass the 30-day cache"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist",
    )),
) -> Any:
    """Fetch Wikidata enrichment data for an authority record."""
    return await WikidataService.fetch_enrichment(
        db, record_id=authority_id, refresh=refresh
    )


@router.post("/{authority_id}/wikidata/link", response_model=MessageResponse)
async def link_wikidata(
    authority_id: int,
    body: WikidataLinkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist",
    )),
) -> MessageResponse:
    """Link an authority record to a Wikidata entity and cache enrichment."""
    await WikidataService.link(
        db, record_id=authority_id, qid=body.qid, acting_user_id=current_user.id
    )
    return MessageResponse(detail="Wikidata link created")


@router.delete("/{authority_id}/wikidata/link", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_wikidata(
    authority_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist",
    )),
) -> None:
    """Remove the Wikidata link from an authority record."""
    await WikidataService.unlink(db, record_id=authority_id, acting_user_id=current_user.id)
