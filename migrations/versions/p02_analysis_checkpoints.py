"""Add durable analysis checkpoints."""

import sqlalchemy as sa
from alembic import op

revision = "p02_analysis_checkpoints"
down_revision = "p01_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the durable analysis checkpoint table."""

    bind = op.get_bind()
    if sa.inspect(bind).has_table("analysis_checkpoints"):
        return
    op.create_table(
        "analysis_checkpoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("cursor", sa.Integer(), nullable=False),
        sa.Column("extractions", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id"),
    )
    op.create_index(
        "ix_analysis_checkpoints_run_id",
        "analysis_checkpoints",
        ["run_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove durable analysis checkpoints."""

    op.drop_index("ix_analysis_checkpoints_run_id", table_name="analysis_checkpoints")
    op.drop_table("analysis_checkpoints")
