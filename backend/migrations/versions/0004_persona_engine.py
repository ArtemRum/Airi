"""Persona Engine: идентичность, черты, состояние, наблюдения, предложения.

Revision ID: 0004_persona_engine
Revises: 0003_memory_system
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_persona_engine"
down_revision: str | None = "0003_memory_system"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "persona_identity",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(200), nullable=False),
        sa.Column("values_json", sa.JSON(), nullable=False),
        sa.Column("principles_json", sa.JSON(), nullable=False),
        sa.Column("boundaries_json", sa.JSON(), nullable=False),
        sa.Column("quirks_json", sa.JSON(), nullable=False),
        sa.Column("self_concept", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "persona_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("affect_enabled", sa.Boolean(), nullable=False),
        sa.Column("affect_decay_rate", sa.Float(), nullable=False),
        sa.Column("affect_transition_limit", sa.Float(), nullable=False),
        sa.Column("affect_min_delta", sa.Float(), nullable=False),
        sa.Column("affect_baseline_json", sa.JSON(), nullable=False),
        sa.Column("adaptation_enabled", sa.Boolean(), nullable=False),
        sa.Column("adaptation_mode", sa.String(16), nullable=False),
        sa.Column("adaptation_max_change_per_period", sa.Float(), nullable=False),
        sa.Column("adaptation_period_days", sa.Integer(), nullable=False),
        sa.Column("initiative_level", sa.String(16), nullable=False),
        sa.Column("initiative_cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("initiative_max_per_hour", sa.Integer(), nullable=False),
        sa.Column("initiative_paused", sa.Boolean(), nullable=False),
        sa.Column("initiative_categories_json", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "persona_traits",
        sa.Column("trait", sa.String(32), nullable=False),
        sa.Column("baseline", sa.Float(), nullable=False),
        sa.Column("initial_baseline", sa.Float(), nullable=False),
        sa.Column("learned_adjustment", sa.Float(), nullable=False),
        sa.Column("locked", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("trait"),
    )
    op.create_table(
        "persona_affective_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("valence", sa.Float(), nullable=False),
        sa.Column("arousal", sa.Float(), nullable=False),
        sa.Column("engagement", sa.Float(), nullable=False),
        sa.Column("tension", sa.Float(), nullable=False),
        sa.Column("energy", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "persona_state_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("deltas_json", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "persona_observations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("signature"),
    )
    op.create_index("ix_persona_observations_kind", "persona_observations", ["kind", "created_at"])
    op.create_table(
        "persona_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("trait", sa.String(32), nullable=True),
        sa.Column("delta", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("sources_json", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("observation_signature", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("decision_note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("observation_signature", name="uq_persona_proposal_signature"),
    )
    op.create_index("ix_persona_proposals_status", "persona_proposals", ["status", "created_at"])
    op.create_table(
        "persona_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("entity", sa.String(32), nullable=False),
        sa.Column("action", sa.String(48), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("before_json", sa.JSON(), nullable=False),
        sa.Column("after_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_persona_history_created", "persona_history", ["created_at"])
    op.create_table(
        "persona_initiative_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_persona_initiative_created", "persona_initiative_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_persona_initiative_created", "persona_initiative_events")
    op.drop_table("persona_initiative_events")
    op.drop_index("ix_persona_history_created", "persona_history")
    op.drop_table("persona_history")
    op.drop_index("ix_persona_proposals_status", "persona_proposals")
    op.drop_table("persona_proposals")
    op.drop_index("ix_persona_observations_kind", "persona_observations")
    op.drop_table("persona_observations")
    op.drop_table("persona_state_events")
    op.drop_table("persona_affective_state")
    op.drop_table("persona_traits")
    op.drop_table("persona_settings")
    op.drop_table("persona_identity")
