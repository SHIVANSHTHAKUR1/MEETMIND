"""Add deterministic meeting takeaways."""

import sqlalchemy as sa
from alembic import op

revision = "p04_meeting_takeaways"
down_revision = "p03_analysis_retry_count"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the persisted takeaways JSON column."""

    bind = op.get_bind()
    if any(
        column["name"] == "takeaways"
        for column in sa.inspect(bind).get_columns("meetings")
    ):
        return
    with op.batch_alter_table("meetings") as batch:
        batch.add_column(
            sa.Column("takeaways", sa.JSON(), nullable=False, server_default="[]")
        )


def downgrade() -> None:
    """Remove the persisted takeaways column."""

    with op.batch_alter_table("meetings") as batch:
        batch.drop_column("takeaways")
