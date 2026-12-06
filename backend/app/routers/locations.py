"""Locations router — CRUD for controlled place entities plus linked documents and events."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_user, require_role
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.links import LinkedDocument, LinkedEvent
from app.services.location_service import LocationService

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class LocationCreate(BaseModel):
    authorized_name: str = Field(min_length=1, max_length=500)
    variant_names: str | None = None
    location_type_id: int | None = None
    geo_latitude: float | None = None
    geo_longitude: float | None = None
    address: str | None = None
    description: str | None = None
    date_established: date | None = None
    date_ceased: date | None = None
    parent_location_id: int | None = None
    wikidata_qid: str | None = None
    is_public: bool = False
    public_description: str | None = None


class LocationUpdate(BaseModel):
    authorized_name: str | None = None
    variant_names: str | None = None
    location_type_id: int | None = None
    geo_latitude: float | None = None
    geo_longitude: float | None = None
    address: str | None = None
    description: str | None = None
    date_established: date | None = None
    date_ceased: date | None = None
    parent_location_id: int | None = None
    wikidata_qid: str | None = None
    is_public: bool | None = None
    public_description: str | None = None


class LocationOut(BaseModel):
    id: int
    authorized_name: str
    variant_names: str | None = None
    location_type_id: int | None = None
    geo_latitude: float | None = None
    geo_longitude: float | None = None
    address: str | None = None
    description: str | None = None
    date_established: date | None = None
    date_ceased: date | None = None
    parent_location_id: int | None = None
    wikidata_qid: str | None = None
    is_public: bool = False
    public_description: str | None = None

    class Config:
        from_attributes = True


class DocumentLocationLinkOut(BaseModel):
    id: int
    document_id: int
    location_id: int
    link_type: str
    notes: str | None = None
    document: LinkedDocument

    class Config:
        from_attributes = True


class EventLocationLinkOut(BaseModel):
    id: int
    event_id: int
    location_id: int
    link_type: str
    notes: str | None = None
    event: LinkedEvent

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.get("", response_model=PaginatedResponse[LocationOut])
async def list_locations(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    q: str | None = Query(None, description="Name search"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List locations with pagination and optional search."""

    return await LocationService.list_locations(
        db, page=page, per_page=per_page, q=q,
    )


@router.post("", response_model=LocationOut, status_code=status.HTTP_201_CREATED)
async def create_location(
    body: LocationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Create a new location entity."""

    return await LocationService.create(
        db, data=body.model_dump(), created_by=current_user.id
    )


@router.get("/{location_id}", response_model=LocationOut)
async def get_location(
    location_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Retrieve a single location by ID."""

    return await LocationService.get(db, location_id=location_id)


@router.patch("/{location_id}", response_model=LocationOut)
async def update_location(
    location_id: int,
    body: LocationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        "superadmin", "admin", "archivist", "contributor",
    )),
) -> Any:
    """Update a location entity."""

    return await LocationService.update(
        db,
        location_id=location_id,
        data=body.model_dump(exclude_unset=True),
        acting_user_id=current_user.id,
    )


@router.delete("/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_location(
    location_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin", "admin")),
) -> None:
    """Delete a location entity."""

    await LocationService.delete(db, location_id=location_id, acting_user_id=current_user.id)


# ---------------------------------------------------------------------------
# Linked entities
# ---------------------------------------------------------------------------


@router.get(
    "/{location_id}/documents", response_model=PaginatedResponse[DocumentLocationLinkOut]
)
async def list_location_documents(
    location_id: int,
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List all documents linked to this location."""

    await LocationService.get(db, location_id=location_id)
    return await LocationService.get_linked_documents(
        db, location_id=location_id, page=page, per_page=per_page, viewer=current_user,
    )


@router.get("/{location_id}/events", response_model=PaginatedResponse[EventLocationLinkOut])
async def list_location_events(
    location_id: int,
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List all events at this location."""

    await LocationService.get(db, location_id=location_id)
    return await LocationService.get_linked_events(
        db, location_id=location_id, page=page, per_page=per_page,
    )
