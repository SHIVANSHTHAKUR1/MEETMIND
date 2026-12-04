"""Add explicit email draft approval timestamps."""

import sqlalchemy as sa
from alembic import op

revision = "p05_delivery_approval"
down_revision = "p04_meeting_takeaways"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the approval timestamp to delivery records."""

    bind = op.get_bind()
    if any(
        column["name"] == "approved_at"
        for column in sa.inspect(bind).get_columns("deliveries")
    ):
        return
    with op.batch_alter_table("deliveries") as batch:
        batch.add_column(sa.Column("approved_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    """Remove the delivery approval timestamp."""

    with op.batch_alter_table("deliveries") as batch:
        batch.drop_column("approved_at")
