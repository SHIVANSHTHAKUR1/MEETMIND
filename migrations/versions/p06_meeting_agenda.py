"""Add an optional agenda to meetings."""

import sqlalchemy as sa
from alembic import op

revision = "p06_meeting_agenda"
down_revision = "p05_delivery_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the agenda column to meetings."""

    bind = op.get_bind()
    if any(column["name"] == "agenda" for column in sa.inspect(bind).get_columns("meetings")):
        return
    with op.batch_alter_table("meetings") as batch:
        batch.add_column(sa.Column("agenda", sa.Text(), nullable=True))


def downgrade() -> None:
    """Remove the agenda column from meetings."""

    with op.batch_alter_table("meetings") as batch:
        batch.drop_column("agenda")
