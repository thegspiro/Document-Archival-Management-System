"""Wikidata integration for authority records (CLAUDE.md §25).

All Wikidata calls are server-side; enrichment is cached on the authority
record and refreshed when older than 30 days or on demand.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.authority_record import AuthorityRecord
from app.services.authority_service import AuthorityService

CACHE_MAX_AGE = timedelta(days=30)


class WikidataService:
    """Link, unlink and fetch Wikidata enrichment for authority records."""

    @staticmethod
    def _is_fresh(record: AuthorityRecord) -> bool:
        synced = record.wikidata_last_synced_at
        enrichment = record.wikidata_enrichment
        if synced is None or enrichment is None or "error" in enrichment:
            return False
        if synced.tzinfo is None:
            synced = synced.replace(tzinfo=timezone.utc)
        return datetime.now(tz=timezone.utc) - synced < CACHE_MAX_AGE

    @staticmethod
    async def fetch_enrichment(
        db: AsyncSession, *, record_id: int, refresh: bool = False
    ) -> dict[str, Any]:
        """Return enrichment, refreshing the cache when stale or requested."""
        record = await AuthorityService.get(db, record_id=record_id)
        if not record.wikidata_qid:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Authority record is not linked to Wikidata",
            )
        if not refresh and WikidataService._is_fresh(record):
            return record.wikidata_enrichment
        return await AuthorityService.wikidata_fetch(db, record_id=record_id)

    @staticmethod
    async def link(
        db: AsyncSession, *, record_id: int, qid: str, acting_user_id: int | None = None
    ) -> AuthorityRecord:
        return await AuthorityService.wikidata_link(
            db, record_id=record_id, qid=qid, acting_user_id=acting_user_id
        )

    @staticmethod
    async def unlink(
        db: AsyncSession, *, record_id: int, acting_user_id: int | None = None
    ) -> AuthorityRecord:
        return await AuthorityService.wikidata_unlink(
            db, record_id=record_id, acting_user_id=acting_user_id
        )
