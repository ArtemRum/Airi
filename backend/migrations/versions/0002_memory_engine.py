"""Memory Engine: записи, источники и связи воспоминаний.

Revision ID: 0002_memory_engine
Revises: 0001_baseline
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_memory_engine"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = (
    "short_term",
    "working",
    "episodic",
    "semantic",
    "procedural",
    "prospective",
    "core",
)
STATUSES = ("candidate", "active", "superseded", "archived")


def upgrade() -> None:
    op.create_table(
        "memory_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=True),
        sa.Column("last_accessed_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("dedup_key", sa.String(length=64), nullable=True),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('" + "','".join(KINDS) + "')", name="ck_memory_kind"
        ),
        sa.CheckConstraint(
            "status IN ('" + "','".join(STATUSES) + "')", name="ck_memory_status"
        ),
        sa.CheckConstraint(
            "importance >= 0 AND importance <= 1", name="ck_memory_importance"
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_memory_confidence"
        ),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_memory_items_kind_status", "memory_items", ["kind", "status"], unique=False
    )
    op.create_index(
        "ix_memory_items_session_updated",
        "memory_items",
        ["session_id", "updated_at"],
        unique=False,
    )
    op.create_index(
        "ix_memory_items_dedup", "memory_items", ["dedup_key"], unique=True
    )
    op.create_table(
        "memory_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("memory_item_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=True),
        sa.Column("source_excerpt", sa.Text(), nullable=True),
        sa.Column("evidence_type", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["memory_item_id"], ["memory_items.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "memory_relations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_item_id", sa.Uuid(), nullable=False),
        sa.Column("target_item_id", sa.Uuid(), nullable=False),
        sa.Column("relation_type", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_memory_relation_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["source_item_id"], ["memory_items.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["target_item_id"], ["memory_items.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_memory_relations_target", "memory_relations", ["target_item_id"], unique=False
    )
    op.create_index(
        "uq_memory_relation",
        "memory_relations",
        ["source_item_id", "target_item_id", "relation_type"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_memory_relation", table_name="memory_relations")
    op.drop_index("ix_memory_relations_target", table_name="memory_relations")
    op.drop_table("memory_relations")
    op.drop_table("memory_sources")
    op.drop_index("ix_memory_items_dedup", table_name="memory_items")
    op.drop_index("ix_memory_items_session_updated", table_name="memory_items")
    op.drop_index("ix_memory_items_kind_status", table_name="memory_items")
    op.drop_table("memory_items")
