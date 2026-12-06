"""Add FULLTEXT index on document_files.ocr_text for search

Revision ID: 003
Revises: 002
Create Date: 2026-12-06
"""
from typing import Sequence, Union

from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE document_files ADD FULLTEXT INDEX ft_document_files_ocr (ocr_text)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE document_files DROP INDEX ft_document_files_ocr")
