"""Add analysis retry count."""

import sqlalchemy as sa
from alembic import op

revision = "p03_analysis_retry_count"
down_revision = "p02_analysis_checkpoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add retry tracking to analysis runs."""

    bind = op.get_bind()
    if any(
        column["name"] == "retry_count"
        for column in sa.inspect(bind).get_columns("analysis_runs")
    ):
        return
    with op.batch_alter_table("analysis_runs") as batch:
        batch.add_column(
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    """Remove retry tracking from analysis runs."""

    with op.batch_alter_table("analysis_runs") as batch:
        batch.drop_column("retry_count")
