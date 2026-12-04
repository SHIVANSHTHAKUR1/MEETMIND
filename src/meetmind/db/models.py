"""Portable SQLAlchemy models for the documented MeetMind schema."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from meetmind.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from meetmind.domain.enums import (
    ActionStatus,
    AttendanceSource,
    DeliveryStatus,
    JobStatus,
    JobType,
    MeetingSource,
    MeetingStatus,
    QuestionStatus,
)


def enum_column(enum_type: type[Any]) -> Enum:
    """Create a string-backed SQLAlchemy enum column type."""

    return Enum(
        enum_type, native_enum=False, values_callable=lambda values: [e.value for e in values]
    )


class Person(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """A person identified within one account by normalized email."""

    __tablename__ = "people"
    __table_args__ = (UniqueConstraint("owner_id", "email", name="uq_people_owner_email"),)

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)


class Account(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """An authenticated workspace owner."""

    __tablename__ = "accounts"

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(255))


class Meeting(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """A meeting and its processing lifecycle."""

    __tablename__ = "meetings"

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    agenda: Mapped[str | None] = mapped_column(Text)
    held_at: Mapped[datetime] = mapped_column(nullable=False)
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[MeetingSource] = mapped_column(enum_column(MeetingSource), nullable=False)
    status: Mapped[MeetingStatus] = mapped_column(
        enum_column(MeetingStatus), default=MeetingStatus.CREATED, nullable=False
    )
    language: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    agentcall_joined_at: Mapped[datetime | None] = mapped_column()
    overview: Mapped[str | None] = mapped_column(Text)
    takeaways: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    audio_path: Mapped[str | None] = mapped_column(String(1000))
    external_ref: Mapped[str | None] = mapped_column(String(255))
    error: Mapped[str | None] = mapped_column(Text)
    latest_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL")
    )


class MeetingParticipant(Base):
    """A person's attendance and speaker mapping for a meeting."""

    __tablename__ = "meeting_participants"

    meeting_id: Mapped[UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), primary_key=True
    )
    attended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attendance_source: Mapped[AttendanceSource] = mapped_column(
        enum_column(AttendanceSource), default=AttendanceSource.MANUAL, nullable=False
    )
    speaker_label: Mapped[str | None] = mapped_column(String(100))


class TranscriptSegment(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One ordered, speaker-labelled transcript segment."""

    __tablename__ = "transcript_segments"
    __table_args__ = (
        UniqueConstraint("meeting_id", "idx"),
        Index("ix_transcript_meeting_idx", "meeting_id", "idx"),
    )

    meeting_id: Mapped[UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), index=True
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker_label: Mapped[str] = mapped_column(String(100), nullable=False)
    person_id: Mapped[UUID | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)


class AnalysisRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One extraction attempt for a meeting."""

    __tablename__ = "analysis_runs"

    meeting_id: Mapped[UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_versions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column()


class AnalysisCheckpoint(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """Durable resumable state for one analysis run."""

    __tablename__ = "analysis_checkpoints"
    __table_args__ = (UniqueConstraint("run_id"),)

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True
    )
    cursor: Mapped[int] = mapped_column(Integer, nullable=False)
    extractions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )


class Topic(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """An extracted meeting topic."""

    __tablename__ = "topics"

    meeting_id: Mapped[UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    first_segment_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    order: Mapped[int] = mapped_column(Integer, nullable=False)


class Question(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """An extracted question and optional answer."""

    __tablename__ = "questions"
    __table_args__ = (Index("ix_questions_meeting_status", "meeting_id", "status"),)

    meeting_id: Mapped[UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    topic_id: Mapped[UUID | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"))
    asked_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    asked_by_raw: Mapped[str | None] = mapped_column(String(200))
    question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[QuestionStatus] = mapped_column(
        enum_column(QuestionStatus), default=QuestionStatus.OPEN, nullable=False
    )
    answered_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("people.id", ondelete="SET NULL")
    )
    answered_by_raw: Mapped[str | None] = mapped_column(String(200))
    answer: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)


class Decision(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """An extracted meeting decision."""

    __tablename__ = "decisions"
    __table_args__ = (Index("ix_decisions_meeting", "meeting_id"),)

    meeting_id: Mapped[UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    topic_id: Mapped[UUID | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    superseded_note: Mapped[str | None] = mapped_column(Text)


class DecisionParticipant(Base):
    """A person affected by a decision."""

    __tablename__ = "decision_participants"

    decision_id: Mapped[UUID] = mapped_column(
        ForeignKey("decisions.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), primary_key=True
    )


class ActionItem(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """An extracted task with optional owner and deadline."""

    __tablename__ = "action_items"
    __table_args__ = (
        Index("ix_action_items_assignee_status", "assignee_id", "status"),
        Index("ix_action_items_meeting", "meeting_id"),
    )

    meeting_id: Mapped[UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    task: Mapped[str] = mapped_column(Text, nullable=False)
    assignee_id: Mapped[UUID | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    assignee_raw: Mapped[str | None] = mapped_column(String(200))
    deadline_text: Mapped[str | None] = mapped_column(String(200))
    deadline_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[ActionStatus] = mapped_column(
        enum_column(ActionStatus), default=ActionStatus.PENDING, nullable=False
    )
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    evidence: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)


class Issue(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """An unresolved meeting issue."""

    __tablename__ = "issues"

    meeting_id: Mapped[UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)


class Contribution(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A concise participant contribution."""

    __tablename__ = "contributions"

    meeting_id: Mapped[UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    person_id: Mapped[UUID | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    point: Mapped[str] = mapped_column(String(300), nullable=False)
    evidence: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)


class SpeakerStats(Base):
    """Deterministic speaker statistics for a meeting."""

    __tablename__ = "speaker_stats"

    meeting_id: Mapped[UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("people.id", ondelete="SET NULL"), primary_key=True, nullable=True
    )
    speaker_label: Mapped[str | None] = mapped_column(String(100), primary_key=True, nullable=True)
    turns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    talk_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class Delivery(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """A personalized email draft or delivery record."""

    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("meeting_id", "person_id"),)

    meeting_id: Mapped[UUID] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    person_id: Mapped[UUID] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[DeliveryStatus] = mapped_column(
        enum_column(DeliveryStatus), default=DeliveryStatus.DRAFT, nullable=False
    )
    approved_at: Mapped[datetime | None] = mapped_column()
    sent_at: Mapped[datetime | None] = mapped_column()
    error: Mapped[str | None] = mapped_column(Text)


class Job(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A tracked asynchronous operation."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status", "status"),)

    meeting_id: Mapped[UUID | None] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"))
    type: Mapped[JobType] = mapped_column(enum_column(JobType), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus), default=JobStatus.QUEUED, nullable=False
    )
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column()
    finished_at: Mapped[datetime | None] = mapped_column()


class LLMUsage(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Token and estimated cost telemetry for one model call."""

    __tablename__ = "llm_usage"

    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"))
    meeting_id: Mapped[UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), index=True
    )
    node: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    est_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0, nullable=False)
