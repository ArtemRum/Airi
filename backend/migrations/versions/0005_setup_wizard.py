"""Airi Setup Wizard: статус, версия схемы, черновик и применённые ответы.

Revision ID: 0005_setup_wizard
Revises: 0004_persona_engine
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_setup_wizard"
down_revision: str | None = "0004_persona_engine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "setup_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("draft_step", sa.Integer(), nullable=False),
        sa.Column("draft_json", sa.JSON(), nullable=True),
        sa.Column("applied_json", sa.JSON(), nullable=True),
        sa.Column("completion_signature", sa.String(64), nullable=True),
        sa.Column("applied_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("setup_state")
