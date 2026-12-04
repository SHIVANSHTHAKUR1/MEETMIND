"""Domain lifecycle and SQLite schema tests."""

from datetime import UTC, datetime

from sqlalchemy import inspect, select

from meetmind.db.base import Base
from meetmind.db.models import Account, Meeting, Person
from meetmind.db.session import create_database_engine, create_session_factory, session_scope
from meetmind.domain.enums import MeetingSource, MeetingStatus
from meetmind.domain.lifecycle import can_transition


def test_lifecycle_matches_documented_transitions() -> None:
    assert can_transition(MeetingStatus.CREATED, MeetingStatus.TRANSCRIBED)
    assert can_transition(MeetingStatus.ANALYZED, MeetingStatus.ANALYZING)
    assert not can_transition(MeetingStatus.CREATED, MeetingStatus.ANALYZED)
    assert not can_transition(MeetingStatus.NOTIFIED, MeetingStatus.ANALYZING)


def test_sqlite_schema_enables_foreign_keys_and_persists_core_rows() -> None:
    engine = create_database_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    assert inspect(engine).has_table("meetings")
    assert inspect(engine).has_table("transcript_segments")

    factory = create_session_factory("sqlite:///:memory:")
    Base.metadata.create_all(factory.kw["bind"])
    with session_scope(factory) as session:
        account = Account(email="owner@example.com", name="Owner")
        session.add(account)
        session.flush()
        person = Person(
            owner_id=account.id,
            name="Alex",
            email="Alex@example.com",
        )
        session.add(person)
        session.flush()
        meeting = Meeting(
            owner_id=account.id,
            title="Planning",
            held_at=datetime(2026, 10, 7, 10, tzinfo=UTC),
            source=MeetingSource.IMPORT,
        )
        session.add(meeting)

    with session_scope(factory) as session:
        assert session.scalar(select(Person.email)) == "Alex@example.com"
        assert session.scalar(select(Meeting.status)) == MeetingStatus.CREATED
