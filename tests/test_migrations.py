"""Database migration tests."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from meetmind.config import get_settings


def test_migrations_create_checkpoint_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apply all migrations and verify the durable checkpoint schema."""

    monkeypatch.setenv("LEGACY_OWNER_EMAIL", "migration-owner@example.com")
    get_settings.cache_clear()
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "p05_delivery_approval")
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE meetings DROP COLUMN agenda"))
    engine.dispose()
    command.upgrade(config, "head")

    engine = create_engine(database_url)
    inspector = inspect(engine)
    assert "analysis_checkpoints" in inspector.get_table_names()
    meeting_columns = {column["name"] for column in inspector.get_columns("meetings")}
    assert {"takeaways", "agenda", "agentcall_joined_at"} <= meeting_columns
    delivery_columns = {column["name"] for column in inspector.get_columns("deliveries")}
    assert "approved_at" in delivery_columns
    columns = {column["name"] for column in inspector.get_columns("analysis_checkpoints")}
    assert {"run_id", "cursor", "extractions"} <= columns
    assert inspector.get_unique_constraints("analysis_checkpoints")[0]["column_names"] == [
        "run_id"
    ]
    assert inspector.has_table("accounts")
    assert "owner_id" in meeting_columns
    engine.dispose()
    get_settings.cache_clear()


def test_account_migration_backfills_existing_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Assign pre-account meetings and people to the configured legacy owner."""

    import uuid

    from sqlalchemy import Column, MetaData, String, Table, Uuid

    monkeypatch.setenv("LEGACY_OWNER_EMAIL", "legacy-owner@example.com")
    get_settings.cache_clear()
    database_url = f"sqlite:///{tmp_path / 'legacy.db'}"
    engine = create_engine(database_url)
    metadata = MetaData()
    meetings = Table(
        "meetings",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column("title", String(300), nullable=False),
    )
    people = Table(
        "people",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column("name", String(200), nullable=False),
        Column("email", String(320), nullable=False, unique=True),
    )
    meeting_id = uuid.uuid4()
    person_id = uuid.uuid4()
    with engine.begin() as connection:
        metadata.create_all(connection)
        connection.execute(meetings.insert().values(id=meeting_id, title="Legacy meeting"))
        connection.execute(
            people.insert().values(
                id=person_id, name="Legacy participant", email="person@example.com"
            )
        )
    engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.stamp(config, "p07_agentcall_joined_at")
    command.upgrade(config, "head")

    engine = create_engine(database_url)
    with engine.connect() as connection:
        owner = connection.execute(
            text("SELECT id FROM accounts WHERE email = :email"),
            {"email": "legacy-owner@example.com"},
        ).scalar_one()
        assert connection.execute(
            text("SELECT owner_id FROM meetings WHERE id = :id"), {"id": meeting_id.hex}
        ).scalar_one() == owner
        assert connection.execute(
            text("SELECT owner_id FROM people WHERE id = :id"), {"id": person_id.hex}
        ).scalar_one() == owner
    assert any(
        set(constraint["column_names"]) == {"owner_id", "email"}
        for constraint in inspect(engine).get_unique_constraints("people")
    )
    engine.dispose()
    get_settings.cache_clear()
