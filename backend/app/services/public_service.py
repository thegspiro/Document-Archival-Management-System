"""Read-only queries backing the unauthenticated public site (CLAUDE.md §12).

Every query here applies the public document rules of §12.6. Annotations,
review data and staff-only fields are never returned.
"""

from datetime import date
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.arrangement import ArrangementNode
from app.models.authority_record import AuthorityRecord
from app.models.document import Document
from app.models.document_file import DocumentFile
from app.models.document_location_link import DocumentLocationLink
from app.models.document_page import DocumentPage
from app.models.document_term import DocumentTerm
from app.models.document_version_group import DocumentVersionGroup
from app.models.event import Event
from app.models.event_authority_link import EventAuthorityLink
from app.models.event_document_link import EventDocumentLink
from app.models.event_location_link import EventLocationLink
from app.models.exhibition import Exhibition, ExhibitionPage
from app.models.location import Location
from app.models.public_page import PublicPage
from app.models.system_setting import SystemSetting
from app.schemas.public import (
    PublicDocument,
    PublicExhibition,
    PublicExhibitionPage,
)
from app.services.file_service import FileService
from app.services.search_service import SearchService

DEFAULT_ADVISORY_TEXT = (
    "This item may contain language or content that reflects historical attitudes "
    "that are harmful or offensive to modern readers."
)
MAP_ITEMS_LIMIT = 1000


def public_document_filter() -> ColumnElement[bool]:
    """SQL predicate for §12.6 / §20.4: public, not embargoed, not tombstoned, and,
    for versioned documents, the group's public version (canonical when unset)."""
    public_version = (
        select(
            func.coalesce(
                DocumentVersionGroup.public_document_id,
                DocumentVersionGroup.canonical_document_id,
            )
        )
        .where(DocumentVersionGroup.id == Document.version_group_id)
        .correlate(Document)
        .scalar_subquery()
    )
    return and_(
        Document.is_public.is_(True),
        or_(Document.version_group_id.is_(None), Document.id == public_version),
        or_(Document.embargo_end_date.is_(None), Document.embargo_end_date <= date.today()),
        Document.availability_status == "available",
    )


def files_with_hidden_pages() -> Select:
    """IDs of files with at least one non-public page; their originals stay private."""
    return select(DocumentPage.document_file_id).where(DocumentPage.is_public.is_(False))


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


async def get_setting(db: AsyncSession, key: str, default: Any = None) -> Any:
    """Return ``system_settings[key]['value']`` or ``default``."""
    value = (
        await db.execute(select(SystemSetting.value).where(SystemSetting.key == key))
    ).scalar_one_or_none()
    if isinstance(value, dict):
        return value.get("value", default)
    return default if value is None else value


class PublicService:
    """Queries for the public exhibition site."""

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    @staticmethod
    async def _public_documents(db: AsyncSession, ids: set[int]) -> dict[int, Document]:
        if not ids:
            return {}
        result = await db.execute(
            select(Document).where(Document.id.in_(ids), public_document_filter())
        )
        return {d.id: d for d in result.scalars().all()}

    @staticmethod
    async def _visible_document(db: AsyncSession, document_id: int) -> Document:
        doc = (
            await db.execute(
                select(Document).where(Document.id == document_id, public_document_filter())
            )
        ).scalar_one_or_none()
        if doc is None:
            raise _not_found("Document")
        return doc

    @staticmethod
    async def get_document(db: AsyncSession, document_id: int) -> dict[str, Any]:
        """Return a public document with its resolved advisory, public creator and
        downloadable files (files whose pages are all public)."""
        doc = await PublicService._visible_document(db, document_id)
        advisory = await PublicService._advisory(db, doc)
        creator = None
        if doc.creator_id is not None:
            creator = (
                await db.execute(
                    select(AuthorityRecord).where(
                        AuthorityRecord.id == doc.creator_id, AuthorityRecord.is_public.is_(True)
                    )
                )
            ).scalar_one_or_none()
        files = await db.execute(
            select(DocumentFile)
            .where(
                DocumentFile.document_id == doc.id,
                DocumentFile.id.not_in(files_with_hidden_pages()),
            )
            .order_by(DocumentFile.sort_order, DocumentFile.id)
        )
        return {
            **{name: getattr(doc, name) for name in PublicDocument.model_fields},
            "has_content_advisory": advisory is not None,
            "content_advisory_note": advisory,
            "creator": creator,
            "files": list(files.scalars().all()),
        }

    @staticmethod
    async def _advisory(db: AsyncSession, doc: Document) -> str | None:
        """Resolve advisory text per §27.2–27.3 (document, then collection, then default)."""
        note: str | None = None
        flagged = doc.has_content_advisory
        if flagged:
            note = doc.content_advisory_note
        elif doc.arrangement_node_id is not None:
            node = await db.get(ArrangementNode, doc.arrangement_node_id)
            if node is not None and node.has_content_advisory:
                flagged = True
                note = node.content_advisory_note
        if not flagged:
            return None
        return note or await get_setting(db, "content_advisory.default_text", DEFAULT_ADVISORY_TEXT)

    @staticmethod
    async def get_document_file(
        db: AsyncSession, document_id: int, file_id: int
    ) -> tuple[Path, str, str]:
        """Return ``(path, media_type, filename)`` for a file whose pages are all public."""
        await PublicService._visible_document(db, document_id)
        hidden = await db.execute(
            files_with_hidden_pages().where(DocumentPage.document_file_id == file_id).limit(1)
        )
        if hidden.scalar_one_or_none() is not None:
            raise _not_found("File")
        return await FileService.download_file(db, document_id=document_id, file_id=file_id)

    @staticmethod
    async def list_document_pages(db: AsyncSession, document_id: int) -> list[dict[str, Any]]:
        """List pages; non-public pages keep their number but withhold content (§12.6)."""
        await PublicService._visible_document(db, document_id)
        result = await db.execute(
            select(DocumentPage, DocumentFile.id)
            .join(DocumentFile, DocumentPage.document_file_id == DocumentFile.id)
            .where(DocumentFile.document_id == document_id)
            .order_by(DocumentFile.sort_order, DocumentFile.id, DocumentPage.page_number)
        )
        return [
            {
                "id": p.id,
                "document_file_id": file_id,
                "page_number": p.page_number,
                "is_public": p.is_public,
                "ocr_text": p.ocr_text if p.is_public else None,
                "thumbnail_path": p.thumbnail_path if p.is_public else None,
            }
            for p, file_id in result.all()
        ]

    @staticmethod
    async def search(db: AsyncSession, **filters: Any) -> dict[str, Any]:
        return await SearchService.search(
            db,
            extra_filter=public_document_filter(),
            ocr_file_filter=DocumentFile.id.not_in(files_with_hidden_pages()),
            **filters,
        )

    @staticmethod
    async def get_map_items(
        db: AsyncSession,
        *,
        term_ids: list[int] | None = None,
        node_id: int | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        document_ids: list[int] | None = None,
    ) -> list[Document]:
        """Return geolocated public documents matching the map query (§12.5)."""
        query = select(Document).where(
            public_document_filter(),
            Document.geo_latitude.is_not(None),
            Document.geo_longitude.is_not(None),
        )
        if document_ids is not None:
            query = query.where(Document.id.in_(document_ids or [-1]))
        if term_ids:
            query = query.where(
                Document.id.in_(
                    select(DocumentTerm.document_id).where(DocumentTerm.term_id.in_(term_ids))
                )
            )
        if node_id is not None:
            node_ids = await PublicService._descendant_ids(db, node_id)
            query = query.where(Document.arrangement_node_id.in_(node_ids))
        if date_from is not None:
            query = query.where(Document.date_start >= date_from)
        if date_to is not None:
            query = query.where(Document.date_start <= date_to)
        result = await db.execute(query.order_by(Document.id).limit(MAP_ITEMS_LIMIT))
        return list(result.scalars().all())

    # ------------------------------------------------------------------
    # Collections
    # ------------------------------------------------------------------

    @staticmethod
    async def _public_node_ids(db: AsyncSession) -> set[int]:
        """IDs of nodes that are public at every ancestor level (§12.6 rule 3)."""
        rows = (
            await db.execute(
                select(ArrangementNode.id, ArrangementNode.parent_id, ArrangementNode.is_public)
            )
        ).all()
        nodes = {r.id: (r.parent_id, r.is_public) for r in rows}
        memo: dict[int, bool] = {}

        def visible(nid: int) -> bool:
            seen: list[int] = []
            cur: int | None = nid
            ok = True
            while cur is not None and cur not in memo and cur not in seen:
                seen.append(cur)
                parent, public = nodes.get(cur, (None, False))
                if not public:
                    ok = False
                    break
                cur = parent
            else:
                if cur is not None and cur in memo:
                    ok = memo[cur]
                elif cur is not None:  # parent cycle
                    ok = False
            for s in seen:
                memo[s] = ok
            return ok

        return {nid for nid in nodes if visible(nid)}

    @staticmethod
    async def _descendant_ids(db: AsyncSession, node_id: int) -> set[int]:
        rows = (await db.execute(select(ArrangementNode.id, ArrangementNode.parent_id))).all()
        children: dict[int, list[int]] = {}
        for r in rows:
            if r.parent_id is not None:
                children.setdefault(r.parent_id, []).append(r.id)
        found, stack = {node_id}, [node_id]
        while stack:
            for child in children.get(stack.pop(), []):
                if child not in found:
                    found.add(child)
                    stack.append(child)
        return found

    @staticmethod
    async def list_collections(db: AsyncSession) -> list[ArrangementNode]:
        ids = await PublicService._public_node_ids(db)
        if not ids:
            return []
        result = await db.execute(
            select(ArrangementNode)
            .where(ArrangementNode.id.in_(ids))
            .order_by(ArrangementNode.sort_order, ArrangementNode.id)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_collection(db: AsyncSession, node_id: int) -> dict[str, Any]:
        ids = await PublicService._public_node_ids(db)
        if node_id not in ids:
            raise _not_found("Collection")
        node = await db.get(ArrangementNode, node_id)
        child_rows = await db.execute(
            select(ArrangementNode)
            .where(ArrangementNode.parent_id == node_id, ArrangementNode.id.in_(ids))
            .order_by(ArrangementNode.sort_order, ArrangementNode.id)
        )
        children = list(child_rows.scalars().all())
        docs = await db.execute(
            select(Document)
            .where(Document.arrangement_node_id == node_id, public_document_filter())
            .order_by(Document.date_start, Document.id)
        )
        return {
            "collection": node,
            "children": children,
            "documents": list(docs.scalars().all()),
        }

    # ------------------------------------------------------------------
    # Authority, locations, events
    # ------------------------------------------------------------------

    @staticmethod
    async def get_authority(db: AsyncSession, authority_id: int) -> dict[str, Any]:
        record = (
            await db.execute(
                select(AuthorityRecord).where(
                    AuthorityRecord.id == authority_id, AuthorityRecord.is_public.is_(True)
                )
            )
        ).scalar_one_or_none()
        if record is None:
            raise _not_found("Authority record")
        docs = await db.execute(
            select(Document)
            .where(Document.creator_id == authority_id, public_document_filter())
            .order_by(Document.date_start, Document.id)
        )
        return {"authority": record, "documents": list(docs.scalars().all())}

    @staticmethod
    async def list_locations(db: AsyncSession) -> list[Location]:
        result = await db.execute(
            select(Location).where(Location.is_public.is_(True)).order_by(Location.authorized_name)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_location(db: AsyncSession, location_id: int) -> dict[str, Any]:
        loc = (
            await db.execute(
                select(Location).where(Location.id == location_id, Location.is_public.is_(True))
            )
        ).scalar_one_or_none()
        if loc is None:
            raise _not_found("Location")
        docs = await db.execute(
            select(Document)
            .join(DocumentLocationLink, DocumentLocationLink.document_id == Document.id)
            .where(DocumentLocationLink.location_id == location_id, public_document_filter())
            .order_by(Document.id)
        )
        events = await db.execute(
            select(Event)
            .join(EventLocationLink, EventLocationLink.event_id == Event.id)
            .where(EventLocationLink.location_id == location_id, Event.is_public.is_(True))
            .order_by(Event.date_start, Event.id)
        )
        return {
            "location": loc,
            "documents": list(docs.scalars().unique().all()),
            "events": list(events.scalars().unique().all()),
        }

    @staticmethod
    async def list_events(db: AsyncSession) -> list[Event]:
        result = await db.execute(
            select(Event)
            .where(Event.is_public.is_(True))
            .order_by(Event.date_start.is_(None), Event.date_start, Event.id)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_event(db: AsyncSession, event_id: int) -> dict[str, Any]:
        event = (
            await db.execute(select(Event).where(Event.id == event_id, Event.is_public.is_(True)))
        ).scalar_one_or_none()
        if event is None:
            raise _not_found("Event")
        docs = await db.execute(
            select(Document)
            .join(EventDocumentLink, EventDocumentLink.document_id == Document.id)
            .where(EventDocumentLink.event_id == event_id, public_document_filter())
            .order_by(Document.id)
        )
        people = await db.execute(
            select(AuthorityRecord)
            .join(EventAuthorityLink, EventAuthorityLink.authority_id == AuthorityRecord.id)
            .where(EventAuthorityLink.event_id == event_id, AuthorityRecord.is_public.is_(True))
            .order_by(AuthorityRecord.authorized_name)
        )
        places = await db.execute(
            select(Location)
            .join(EventLocationLink, EventLocationLink.location_id == Location.id)
            .where(EventLocationLink.event_id == event_id, Location.is_public.is_(True))
            .order_by(Location.authorized_name)
        )
        return {
            "event": event,
            "documents": list(docs.scalars().unique().all()),
            "authorities": list(people.scalars().unique().all()),
            "locations": list(places.scalars().unique().all()),
        }

    # ------------------------------------------------------------------
    # Static pages
    # ------------------------------------------------------------------

    @staticmethod
    async def list_static_pages(db: AsyncSession) -> list[PublicPage]:
        result = await db.execute(
            select(PublicPage)
            .where(PublicPage.is_published.is_(True))
            .order_by(PublicPage.sort_order, PublicPage.id)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_static_page(db: AsyncSession, slug: str) -> PublicPage:
        page = (
            await db.execute(
                select(PublicPage).where(PublicPage.slug == slug, PublicPage.is_published.is_(True))
            )
        ).scalar_one_or_none()
        if page is None:
            raise _not_found("Page")
        return page

    # ------------------------------------------------------------------
    # Exhibitions
    # ------------------------------------------------------------------

    @staticmethod
    async def list_exhibitions(db: AsyncSession) -> list[Exhibition]:
        result = await db.execute(
            select(Exhibition)
            .where(Exhibition.is_published.is_(True))
            .order_by(Exhibition.sort_order, Exhibition.id)
        )
        return list(result.scalars().all())

    @staticmethod
    async def _published_exhibition(
        db: AsyncSession, slug: str
    ) -> tuple[Exhibition, list[ExhibitionPage]]:
        exhibition = (
            await db.execute(
                select(Exhibition).where(Exhibition.slug == slug, Exhibition.is_published.is_(True))
            )
        ).scalar_one_or_none()
        if exhibition is None:
            raise _not_found("Exhibition")
        pages = sorted(
            (p for p in exhibition.pages if p.is_public), key=lambda p: (p.sort_order, p.id)
        )
        return exhibition, pages

    @staticmethod
    async def get_exhibition_by_slug(db: AsyncSession, slug: str) -> dict[str, Any]:
        exhibition, pages = await PublicService._published_exhibition(db, slug)
        return {
            **{name: getattr(exhibition, name) for name in PublicExhibition.model_fields},
            "pages": pages,
        }

    @staticmethod
    async def get_exhibition_page(db: AsyncSession, slug: str, page_slug: str) -> dict[str, Any]:
        """Return a public page of a published exhibition with document references resolved.

        References to documents that are not public are removed from both the
        resolved ``documents`` list and the returned block ``content`` (§12.6 rule 4).
        """
        exhibition, pages = await PublicService._published_exhibition(db, slug)
        page = next((p for p in pages if p.slug == page_slug), None)
        if page is None:
            raise _not_found("Page")
        blocks = sorted(page.blocks, key=lambda b: (b.sort_order, b.id))
        referenced: set[int] = set()
        for b in blocks:
            referenced |= _block_document_ids(b.content)
        public_docs = await PublicService._public_documents(db, referenced)
        resolved = []
        for b in blocks:
            content = b.content if isinstance(b.content, dict) else {}
            docs = [
                public_docs[i] for i in sorted(_block_document_ids(content)) if i in public_docs
            ]
            query = content.get("query")
            if b.block_type == "map" and isinstance(query, dict):
                docs = await PublicService.get_map_items(
                    db,
                    term_ids=_int_list(query.get("term_ids")),
                    node_id=_int(query.get("node_id")),
                    date_from=_parse_date(query.get("date_from")),
                    date_to=_parse_date(query.get("date_to")),
                )
            elif b.block_type == "timeline" and isinstance(query, dict):
                docs = await PublicService._timeline_docs(db, query)
            resolved.append(
                {
                    "id": b.id,
                    "block_type": b.block_type,
                    "layout": b.layout,
                    "sort_order": b.sort_order,
                    "content": _public_content(content, set(public_docs)),
                    "documents": docs,
                }
            )
        return {
            **{name: getattr(page, name) for name in PublicExhibitionPage.model_fields},
            "exhibition": exhibition,
            "blocks": resolved,
        }

    @staticmethod
    async def _timeline_docs(db: AsyncSession, query: dict[str, Any]) -> list[Document]:
        stmt = select(Document).where(public_document_filter())
        if term_ids := _int_list(query.get("term_ids")):
            stmt = stmt.where(
                Document.id.in_(
                    select(DocumentTerm.document_id).where(DocumentTerm.term_id.in_(term_ids))
                )
            )
        if (node_id := _int(query.get("node_id"))) is not None:
            ids = await PublicService._descendant_ids(db, node_id)
            stmt = stmt.where(Document.arrangement_node_id.in_(ids))
        if (d := _parse_date(query.get("date_from"))) is not None:
            stmt = stmt.where(Document.date_start >= d)
        if (d := _parse_date(query.get("date_to"))) is not None:
            stmt = stmt.where(Document.date_start <= d)
        result = await db.execute(
            stmt.order_by(Document.date_start, Document.id).limit(MAP_ITEMS_LIMIT)
        )
        return list(result.scalars().all())


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _int_list(value: Any) -> list[int] | None:
    if not isinstance(value, list):
        return None
    return [v for v in value if _int(v) is not None] or None


def _block_document_ids(content: Any) -> set[int]:
    """Collect document IDs referenced by a block's content JSON (§12.5)."""
    if not isinstance(content, dict):
        return set()
    ids: set[int] = set()
    if (single := _int(content.get("document_id"))) is not None:
        ids.add(single)
    ids.update(_int_list(content.get("document_ids")) or [])
    items = content.get("items")
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and (doc_id := _int(item.get("document_id"))) is not None:
            ids.add(doc_id)
    return ids


def _public_content(content: dict[str, Any], public_ids: set[int]) -> dict[str, Any]:
    """Copy of block content with references to non-public documents removed."""
    clean = dict(content)
    single = _int(clean.get("document_id"))
    if "document_id" in clean and single not in public_ids:
        for key in ("document_id", "file_id", "caption"):
            clean.pop(key, None)
    if isinstance(clean.get("document_ids"), list):
        clean["document_ids"] = [i for i in clean["document_ids"] if i in public_ids]
    if isinstance(clean.get("items"), list):
        clean["items"] = [
            item
            for item in clean["items"]
            if isinstance(item, dict)
            and ("document_id" not in item or item["document_id"] in public_ids)
        ]
    return clean
