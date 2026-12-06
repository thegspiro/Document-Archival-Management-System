"""Permanent URL resolution and tombstones (CLAUDE.md §26)."""

from html import escape

from fastapi import HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.arrangement import ArrangementNode
from app.models.document import Document
from app.services.public_service import get_setting, public_document_filter


def _page(title: str, body: str, status_code: int) -> HTMLResponse:
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title></head><body><main>{body}</main></body></html>"
    )
    return HTMLResponse(content=html, status_code=status_code)


class PersistentUrlService:
    """Resolve ``/d/{accession_number}`` and ``/ark/{naan}/{id}`` URLs."""

    @staticmethod
    async def _is_publicly_visible(db: AsyncSession, doc: Document) -> bool:
        visible = await db.execute(
            select(Document.id).where(Document.id == doc.id, public_document_filter())
        )
        return visible.scalar_one_or_none() is not None

    @staticmethod
    async def _get_by_accession(db: AsyncSession, accession_number: str) -> Document:
        doc = (
            await db.execute(select(Document).where(Document.accession_number == accession_number))
        ).scalar_one_or_none()
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
        return doc

    @staticmethod
    async def resolve_by_accession(db: AsyncSession, accession_number: str) -> HTMLResponse:
        """Return the public document page (200) or a tombstone (410 / 503) per §26.3."""
        doc = await PersistentUrlService._get_by_accession(db, accession_number)
        if await PersistentUrlService._is_publicly_visible(db, doc):
            return PersistentUrlService._document_page(doc)
        code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if doc.availability_status == "temporarily_unavailable"
            else status.HTTP_410_GONE
        )
        return await PersistentUrlService._tombstone(db, doc, code)

    @staticmethod
    def _document_page(doc: Document) -> HTMLResponse:
        viewer_url = f"{settings.BASE_URL.rstrip('/')}/public/documents/{doc.id}"
        parts = [f"<h1>{escape(doc.title)}</h1>"]
        if doc.date_display:
            parts.append(f"<p>{escape(doc.date_display)}</p>")
        parts.append(f"<p>Accession number: {escape(doc.accession_number or '')}</p>")
        if doc.ark_id:
            parts.append(f"<p>ARK: {escape(doc.ark_id)}</p>")
        if doc.scope_and_content:
            parts.append(f"<p>{escape(doc.scope_and_content)}</p>")
        parts.append(f'<p><a href="{escape(viewer_url)}">View this document</a></p>')
        return _page(doc.title, "".join(parts), status.HTTP_200_OK)

    @staticmethod
    async def _tombstone(db: AsyncSession, doc: Document, status_code: int) -> HTMLResponse:
        """Render a tombstone revealing only what ``tombstone_disclosure`` permits."""
        institution = await get_setting(db, "institution.name", None) or "the institution"
        contact = f"Contact {escape(str(institution))} for information."
        parts: list[str] = []
        if status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
            msg = "This record is temporarily unavailable."
            if doc.unavailable_until:
                msg += f" Expected return: {doc.unavailable_until.isoformat()}"
            parts.append(f"<p>{escape(msg)}</p>")
        disclosure = doc.tombstone_disclosure or "none"
        if disclosure == "collection_and_accession" and doc.arrangement_node_id is not None:
            node = await db.get(ArrangementNode, doc.arrangement_node_id)
            if node is not None:
                parts.append(f"<p>Collection: {escape(node.title)}</p>")
        if disclosure in ("accession_only", "collection_and_accession"):
            parts.append(f"<p>Accession number: {escape(doc.accession_number or '')}</p>")
            parts.append(f"<p>{contact}</p>")
        else:
            parts.append(f"<p>This item is no longer publicly available. {contact}</p>")
        return _page("Item unavailable", "".join(parts), status_code)

    @staticmethod
    async def resolve_by_ark(db: AsyncSession, naan: str, ark_id: str) -> RedirectResponse:
        """301-redirect a registered ARK to the document's permanent URL (§26.2)."""
        configured = await get_setting(db, "institution.naan", None)
        if not configured or str(configured) != naan:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
        doc = (
            await db.execute(select(Document).where(Document.ark_id == f"ark:/{naan}/{ark_id}"))
        ).scalar_one_or_none()
        if doc is None or not doc.accession_number:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
        return RedirectResponse(
            url=f"{settings.BASE_URL.rstrip('/')}/d/{doc.accession_number}",
            status_code=status.HTTP_301_MOVED_PERMANENTLY,
        )
