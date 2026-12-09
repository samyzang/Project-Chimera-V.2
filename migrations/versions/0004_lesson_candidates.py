"""lesson candidates: reviewer corrections become lessons only once corroborated

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09 18:55:44.772722

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "lesson_candidates",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("workload_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("origin_task_id", sa.UUID(), nullable=False),
        sa.Column("lesson_key", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("removed", sa.Text(), nullable=False),
        sa.Column("added", sa.Text(), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=True),
        sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('edit', 'note')", name=op.f("ck_lesson_candidates_lesson_kind")
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["task_queue.id"],
            name=op.f("fk_lesson_candidates_task_id_task_queue"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workload_id"],
            ["workload_profiles.id"],
            name=op.f("fk_lesson_candidates_workload_id_workload_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lesson_candidates")),
        sa.UniqueConstraint(
            "workload_id",
            "lesson_key",
            "origin_task_id",
            name=op.f("uq_lesson_candidates_workload_id"),
        ),
    )
    op.create_index(
        op.f("ix_lesson_candidates_task_id"), "lesson_candidates", ["task_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema. No enum types were created, so dropping the table is enough."""
    op.drop_index(op.f("ix_lesson_candidates_task_id"), table_name="lesson_candidates")
    op.drop_table("lesson_candidates")
