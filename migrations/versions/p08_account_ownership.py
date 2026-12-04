"""Backfill legacy meetings and people to one authenticated account."""

from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

from meetmind.config import get_settings

revision = "p08_account_ownership"
down_revision = "p07_agentcall_joined_at"
branch_labels = None
depends_on = None

_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
}


def upgrade() -> None:
    """Create accounts and assign all legacy rows to the configured owner."""

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "accounts" not in inspector.get_table_names():
        op.create_table(
            "accounts",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("email", sa.String(320), nullable=False),
            sa.Column("name", sa.String(200), nullable=True),
            sa.Column("password_hash", sa.String(255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_accounts_email", "accounts", ["email"], unique=True)

    owner_email = get_settings().legacy_owner_email
    if not owner_email or not owner_email.strip():
        raise RuntimeError(
            "Set LEGACY_OWNER_EMAIL before upgrading to account ownership."
        )
    owner_email = owner_email.strip().lower()
    accounts = sa.table(
        "accounts",
        sa.column("id", sa.Uuid()),
        sa.column("email", sa.String()),
        sa.column("name", sa.String()),
        sa.column("password_hash", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    owner_id = bind.execute(
        sa.select(accounts.c.id).where(accounts.c.email == owner_email)
    ).scalar_one_or_none()
    if owner_id is None:
        owner_id = uuid4()
        now = datetime.now(UTC)
        bind.execute(
            accounts.insert().values(
                id=owner_id,
                email=owner_email,
                name=None,
                password_hash=None,
                created_at=now,
                updated_at=now,
            )
        )

    for table_name in ("meetings", "people"):
        columns = {column["name"]: column for column in sa.inspect(bind).get_columns(table_name)}
        if "owner_id" not in columns:
            op.add_column(table_name, sa.Column("owner_id", sa.Uuid(), nullable=True))
        table = sa.table(table_name, sa.column("owner_id", sa.Uuid()))
        bind.execute(
            table.update()
            .where(table.c.owner_id.is_(None))
            .values(owner_id=owner_id)
        )

    _ensure_meeting_owner_constraints(bind)
    _ensure_person_owner_constraints(bind)


def _ensure_meeting_owner_constraints(bind: sa.Connection) -> None:
    """Make meeting ownership required and reference the account table."""

    inspector = sa.inspect(bind)
    owner_column = next(
        column for column in inspector.get_columns("meetings") if column["name"] == "owner_id"
    )
    has_foreign_key = any(
        foreign_key["constrained_columns"] == ["owner_id"]
        and foreign_key["referred_table"] == "accounts"
        for foreign_key in inspector.get_foreign_keys("meetings")
    )
    if owner_column["nullable"] or not has_foreign_key:
        with op.batch_alter_table(
            "meetings", naming_convention=_NAMING_CONVENTION
        ) as batch:
            if owner_column["nullable"]:
                batch.alter_column(
                    "owner_id",
                    existing_type=sa.Uuid(),
                    nullable=False,
                )
            if not has_foreign_key:
                batch.create_foreign_key(
                    "fk_meetings_owner_id_accounts",
                    "accounts",
                    ["owner_id"],
                    ["id"],
                    ondelete="CASCADE",
                )


def _ensure_person_owner_constraints(bind: sa.Connection) -> None:
    """Scope person identity to its account and require an account owner."""

    inspector = sa.inspect(bind)
    owner_column = next(
        column for column in inspector.get_columns("people") if column["name"] == "owner_id"
    )
    unique_constraints = inspector.get_unique_constraints("people")
    has_scoped_unique = any(
        set(constraint["column_names"]) == {"owner_id", "email"}
        for constraint in unique_constraints
    )
    email_unique = next(
        (
            constraint
            for constraint in unique_constraints
            if constraint["column_names"] == ["email"]
        ),
        None,
    )
    has_foreign_key = any(
        foreign_key["constrained_columns"] == ["owner_id"]
        and foreign_key["referred_table"] == "accounts"
        for foreign_key in inspector.get_foreign_keys("people")
    )
    if (
        owner_column["nullable"]
        or not has_foreign_key
        or not has_scoped_unique
        or email_unique is not None
    ):
        with op.batch_alter_table(
            "people", naming_convention=_NAMING_CONVENTION
        ) as batch:
            if email_unique is not None:
                batch.drop_constraint(
                    email_unique["name"] or "uq_people_email",
                    type_="unique",
                )
            if owner_column["nullable"]:
                batch.alter_column(
                    "owner_id",
                    existing_type=sa.Uuid(),
                    nullable=False,
                )
            if not has_foreign_key:
                batch.create_foreign_key(
                    "fk_people_owner_id_accounts",
                    "accounts",
                    ["owner_id"],
                    ["id"],
                    ondelete="CASCADE",
                )
            if not has_scoped_unique:
                batch.create_unique_constraint(
                    "uq_people_owner_email",
                    ["owner_id", "email"],
                )


def downgrade() -> None:
    """Remove ownership only when all data still belongs to one account."""

    bind = op.get_bind()
    account_count = bind.execute(sa.text("SELECT COUNT(*) FROM accounts")).scalar_one()
    if account_count > 1:
        raise RuntimeError(
            "Cannot downgrade account ownership after additional accounts exist."
        )

    inspector = sa.inspect(bind)
    person_unique = any(
        set(constraint["column_names"]) == {"owner_id", "email"}
        for constraint in inspector.get_unique_constraints("people")
    )
    person_email_unique = any(
        constraint["column_names"] == ["email"]
        for constraint in inspector.get_unique_constraints("people")
    )
    with op.batch_alter_table(
        "people", naming_convention=_NAMING_CONVENTION
    ) as batch:
        if person_unique:
            batch.drop_constraint("uq_people_owner_email", type_="unique")
        for foreign_key in inspector.get_foreign_keys("people"):
            if foreign_key["constrained_columns"] == ["owner_id"]:
                batch.drop_constraint(
                    foreign_key["name"] or "fk_people_owner_id_accounts",
                    type_="foreignkey",
                )
        batch.drop_column("owner_id")
        if not person_email_unique:
            batch.create_unique_constraint("uq_people_email", ["email"])

    inspector = sa.inspect(bind)
    with op.batch_alter_table(
        "meetings", naming_convention=_NAMING_CONVENTION
    ) as batch:
        for foreign_key in inspector.get_foreign_keys("meetings"):
            if foreign_key["constrained_columns"] == ["owner_id"]:
                batch.drop_constraint(
                    foreign_key["name"] or "fk_meetings_owner_id_accounts",
                    type_="foreignkey",
                )
        batch.drop_column("owner_id")
    op.drop_table("accounts")
