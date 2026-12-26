"""Memory diary: ежедневные записи дневника Airi, обновляемые Sleep Engine.

Revision ID: 0006_memory_diary
Revises: 0005_setup_wizard
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_memory_diary"
down_revision: str | None = "0005_setup_wizard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "memory_diary_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("entry_date", sa.String(length=10), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column("source_count", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_memory_diary_entries_date",
        "memory_diary_entries",
        ["entry_date"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_memory_diary_entries_date", table_name="memory_diary_entries")
    op.drop_table("memory_diary_entries")
