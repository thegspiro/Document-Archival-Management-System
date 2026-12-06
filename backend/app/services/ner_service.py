"""NER suggestion review (CLAUDE.md §24).

Authority records created by the NER worker have ``created_by_ner = TRUE`` and
``created_by = NULL`` until a reviewer accepts them. NER output is never
auto-applied (§24.5).
"""

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.authority_record import AuthorityRecord
from app.models.document_authority_link import DocumentAuthorityLink
from app.services.audit_service import AuditService
from app.services.document_service import DocumentService


def _pending_filter():
    return (AuthorityRecord.created_by_ner.is_(True)) & (AuthorityRecord.created_by.is_(None))


class NerService:
    """Review NER-suggested authority records and trigger NER runs."""

    @staticmethod
    async def list_suggestions(
        db: AsyncSession, *, page: int = 1, per_page: int = 25
    ) -> dict[str, Any]:
        query = select(AuthorityRecord).where(_pending_filter())
        total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
        result = await db.execute(
            query.order_by(AuthorityRecord.id).offset((page - 1) * per_page).limit(per_page)
        )
        items = list(result.scalars().all())
        pages = (total + per_page - 1) // per_page if per_page else 0
        return {"items": items, "total": total, "page": page, "per_page": per_page, "pages": pages}

    @staticmethod
    async def _get_pending(db: AsyncSession, suggestion_id: int) -> AuthorityRecord:
        record = (
            await db.execute(
                select(AuthorityRecord).where(
                    AuthorityRecord.id == suggestion_id, _pending_filter()
                )
            )
        ).scalar_one_or_none()
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="NER suggestion not found"
            )
        return record

    @staticmethod
    async def accept_suggestion(
        db: AsyncSession, *, suggestion_id: int, acting_user_id: int
    ) -> AuthorityRecord:
        """Mark a NER-created authority record as reviewed by ``acting_user_id``."""
        record = await NerService._get_pending(db, suggestion_id)
        record.created_by = acting_user_id
        await db.flush()
        await AuditService.log(
            db,
            user_id=acting_user_id,
            action="authority_record.ner_accept",
            resource_type="authority_record",
            resource_id=record.id,
            detail={"authorized_name": record.authorized_name},
        )
        return record

    @staticmethod
    async def reject_suggestion(
        db: AsyncSession, *, suggestion_id: int, acting_user_id: int
    ) -> None:
        """Permanently remove a pending NER-created authority record."""
        record = await NerService._get_pending(db, suggestion_id)
        await AuditService.log(
            db,
            user_id=acting_user_id,
            action="authority_record.ner_reject",
            resource_type="authority_record",
            resource_id=record.id,
            detail={"authorized_name": record.authorized_name},
        )
        await db.execute(
            delete(DocumentAuthorityLink).where(DocumentAuthorityLink.authority_id == record.id)
        )
        await db.delete(record)
        await db.flush()

    @staticmethod
    async def trigger_ner(db: AsyncSession, *, document_id: int) -> str:
        """Queue the NER worker for a document; returns the Celery task id."""
        await DocumentService.get_document(db, document_id=document_id)
        from app.workers.ner import process_document

        return process_document.delay(document_id).id
