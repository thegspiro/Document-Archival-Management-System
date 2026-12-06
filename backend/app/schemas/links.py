"""Summaries of records nested in link responses, so clients can navigate to them."""

from datetime import date

from pydantic import BaseModel, ConfigDict


class _Linked(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LinkedDocument(_Linked):
    id: int
    title: str
    accession_number: str | None = None
    date_display: str | None = None


class LinkedAuthority(_Linked):
    id: int
    authorized_name: str
    entity_type: str


class LinkedLocation(_Linked):
    id: int
    authorized_name: str


class LinkedEvent(_Linked):
    id: int
    title: str
    date_display: str | None = None
    date_start: date | None = None
