"""p01_initial_schema."""

from alembic import op

from meetmind.db import models  # noqa: F401
from meetmind.db.base import Base

revision = "p01_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the initial schema."""

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    """Drop the initial schema."""

    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
