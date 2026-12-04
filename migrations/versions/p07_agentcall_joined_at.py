"""Persist the timestamp when the AgentCall bot joins."""

import sqlalchemy as sa
from alembic import op

revision = "p07_agentcall_joined_at"
down_revision = "p06_meeting_agenda"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the confirmed AgentCall join timestamp to meetings."""

    bind = op.get_bind()
    if any(
        column["name"] == "agentcall_joined_at"
        for column in sa.inspect(bind).get_columns("meetings")
    ):
        return
    with op.batch_alter_table("meetings") as batch:
        batch.add_column(sa.Column("agentcall_joined_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    """Remove the AgentCall join timestamp from meetings."""

    with op.batch_alter_table("meetings") as batch:
        batch.drop_column("agentcall_joined_at")
