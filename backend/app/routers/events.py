"""Events router — CRUD for historical events plus linked documents, authorities, and locations."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_user, require_role
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.links import LinkedAuthority, LinkedDocument, LinkedLocation
from app.services.authority_service import AuthorityService
from app.services.document_service import DocumentService
from app.services.event_service import EventService
from app.services.location_service import LocationService
from app.services.permission_service import PermissionService

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    event_type_id: int
    date_display: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    primary_location_id: int | None = None
    description: str | None = None
    is_public: bool = False
    public_description: str | None = None


class EventUpdate(BaseModel):
    title: str | None = None
    event_type_id: int | None = None
    date_display: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    primary_location_id: int | None = None
    description: str | None = None
    is_public: bool | None = None
    public_description: str | None = None


class EventOut(BaseModel):
    id: int
    title: str
    event_type_id: int
    date_display: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    primary_location_id: int | None = None
    description: str | None = None
    is_public: bool = False
    public_description: str | None = None

    class Config:
        from_attributes = True


class EventDocumentLinkCreate(BaseModel):
    document_id: int
    link_type: str = "about"
    notes: str | None = None


class EventDocumentLinkOut(BaseModel):
    id: int
    event_id: int
    document_id: int
    link_type: str
    notes: str | None = None

    class Config:
        from_attributes = True


class EventDocumentLinkDetail(EventDocumentLinkOut):
    document: LinkedDocument


class EventAuthorityLinkCreate(BaseModel):
    authority_id: int
    role_id: int
    notes: str | None = None


class EventAuthorityLinkOut(BaseModel):
    id: int
    event_id: int
    authority_id: int
    role_id: int
    notes: str | None = None

    class Config:
        from_attributes = True


class EventAuthorityLinkDetail(EventAuthorityLinkOut):
    authority: LinkedAuthority


class EventLocationLinkCreate(BaseModel):
    location_id: int
    link_type: str = "primary"
    notes: str | None = None


class EventLocationLinkOut(BaseModel):
    id: int
    event_id: int
    location_id: int
    link_type: str
    notes: str | None = None

    class Config:
        from_attributes = True


class EventLocationLinkDetail(EventLocationLinkOut):
    location: LinkedLocation


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.get("", response_model=PaginatedResponse[EventOut])
async def list_events(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    q: str | None = Query(None, description="Title search"),
    event_type_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List events with pagination and optional filters."""

    return await EventService.list_events(
        db, page=page, per_page=per_page, q=q, event_type_id=event_type_id,
    )


@router.post("", response_model=EventOut, status_code=status.HTTP_201_CREATED)
async def create_event(
    body: EventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Create a new event."""

    return await EventService.create(db, data=body.model_dump(), created_by=current_user.id)


@router.get("/{event_id}", response_model=EventOut)
async def get_event(
    event_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Retrieve a single event by ID."""

    return await EventService.get(db, event_id=event_id)


@router.patch("/{event_id}", response_model=EventOut)
async def update_event(
    event_id: int,
    body: EventUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Update an event."""

    return await EventService.update(
        db,
        event_id=event_id,
        data=body.model_dump(exclude_unset=True),
        acting_user_id=current_user.id,
    )


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin", "admin")),
) -> None:
    """Delete an event."""

    await EventService.delete(db, event_id=event_id, acting_user_id=current_user.id)


# ---------------------------------------------------------------------------
# Document links
# ---------------------------------------------------------------------------


@router.get("/{event_id}/documents", response_model=list[EventDocumentLinkDetail])
async def list_event_documents(
    event_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List documents linked to this event."""

    await EventService.get(db, event_id=event_id)
    return await EventService.get_document_links(
        db, event_id=event_id, viewer=current_user
    )


@router.post(
    "/{event_id}/documents",
    response_model=EventDocumentLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_event_document_link(
    event_id: int,
    body: EventDocumentLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Link a document to an event."""

    await EventService.get(db, event_id=event_id)
    doc = await DocumentService.get_document(db, document_id=body.document_id)
    await PermissionService.require_permission(
        db, user=current_user, node_id=doc.arrangement_node_id, action="can_edit"
    )
    return await EventService.add_document_link(
        db,
        event_id=event_id,
        document_id=body.document_id,
        link_type=body.link_type, notes=body.notes,
        created_by=current_user.id,
    )


@router.delete(
    "/{event_id}/documents/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_event_document_link(
    event_id: int,
    link_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> None:
    """Remove a document link from an event."""

    link = await EventService.get_document_link(db, link_id=link_id, event_id=event_id)
    doc = await DocumentService.get_document(db, document_id=link.document_id)
    await PermissionService.require_permission(
        db, user=current_user, node_id=doc.arrangement_node_id, action="can_edit"
    )
    await EventService.delete_document_link(
        db, link_id=link_id, event_id=event_id, acting_user_id=current_user.id
    )


# ---------------------------------------------------------------------------
# Authority links
# ---------------------------------------------------------------------------


@router.get("/{event_id}/authorities", response_model=list[EventAuthorityLinkDetail])
async def list_event_authorities(
    event_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List authority records linked to this event."""

    await EventService.get(db, event_id=event_id)
    return await EventService.get_authority_links(db, event_id=event_id)


@router.post(
    "/{event_id}/authorities",
    response_model=EventAuthorityLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_event_authority_link(
    event_id: int,
    body: EventAuthorityLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Link an authority record to an event with a role."""

    await EventService.get(db, event_id=event_id)
    await AuthorityService.get(db, record_id=body.authority_id)
    return await EventService.add_authority_link(
        db,
        event_id=event_id,
        authority_id=body.authority_id,
        role_id=body.role_id, notes=body.notes,
        created_by=current_user.id,
    )


@router.delete(
    "/{event_id}/authorities/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_event_authority_link(
    event_id: int,
    link_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> None:
    """Remove an authority link from an event."""

    await EventService.delete_authority_link(
        db, link_id=link_id, event_id=event_id, acting_user_id=current_user.id
    )


# ---------------------------------------------------------------------------
# Location links
# ---------------------------------------------------------------------------


@router.get("/{event_id}/locations", response_model=list[EventLocationLinkDetail])
async def list_event_locations(
    event_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List locations linked to this event."""

    await EventService.get(db, event_id=event_id)
    return await EventService.get_location_links(db, event_id=event_id)


@router.post(
    "/{event_id}/locations",
    response_model=EventLocationLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_event_location_link(
    event_id: int,
    body: EventLocationLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Link a location to an event."""

    await EventService.get(db, event_id=event_id)
    await LocationService.get(db, location_id=body.location_id)
    return await EventService.add_location_link(
        db,
        event_id=event_id,
        location_id=body.location_id,
        link_type=body.link_type, notes=body.notes,
        created_by=current_user.id,
    )


@router.delete(
    "/{event_id}/locations/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_event_location_link(
    event_id: int,
    link_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> None:
    """Remove a location link from an event."""

    await EventService.delete_location_link(
        db, link_id=link_id, event_id=event_id, acting_user_id=current_user.id
    )
