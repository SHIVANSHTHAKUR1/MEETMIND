"""Analysis service persistence tests."""

import pytest
from sqlalchemy.orm import sessionmaker

from meetmind.api.schemas.meetings import MeetingCreate
from meetmind.api.schemas.transcripts import TranscriptImport
from meetmind.db.models import (
    ActionItem,
    AnalysisCheckpoint,
    AnalysisRun,
    Decision,
    Meeting,
    Question,
    SpeakerStats,
    Topic,
)
from meetmind.domain.extraction import (
    ActionUpdate,
    AnswerLink,
    ChunkExtraction,
    ExtractedAction,
    ExtractedDecision,
    TopicMention,
)
from meetmind.errors import ConflictError
from meetmind.processing.agent import CallableExtractor
from meetmind.processing.segmentation import TranscriptChunk
from meetmind.services.analysis import analyze_meeting
from meetmind.services.meetings import create_meeting, import_transcript


def test_analysis_persists_structured_results(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Analysis",
            held_at="2026-10-01T10:00:00Z",
            source="import",
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[
                {
                    "speaker": "Jordan",
                    "start": 0,
                    "end": 2,
                    "text": "We chose PostgreSQL. Jordan will configure it.",
                }
            ]
        ),
    )

    extractor = CallableExtractor(
        lambda _: ChunkExtraction(
            topics=[TopicMention(name="Database")],
            decisions=[ExtractedDecision(text="Use PostgreSQL", evidence=[0])],
            action_items=[ExtractedAction(task="Configure PostgreSQL", assignee="Jordan")],
        )
    )
    run = analyze_meeting(session, meeting.id, extractor, model_name="fake-model")

    assert run.status == "succeeded"
    assert session.query(AnalysisRun).count() == 1
    assert session.query(Topic).count() == 1
    assert session.query(Decision).count() == 1
    assert session.query(ActionItem).count() == 1
    assert session.query(AnalysisCheckpoint).count() == 0
    assert meeting.takeaways == []


def test_analysis_releases_database_between_chunk_calls(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Concurrent analysis",
            held_at="2026-10-01T10:00:00Z",
            source="import",
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[
                {"speaker": "A", "start": 0, "end": 1, "text": "first"},
                {"speaker": "A", "start": 1, "end": 2, "text": "second"},
            ]
        ),
    )
    parallel_sessions = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def extract(chunk: TranscriptChunk) -> ChunkExtraction:
        with parallel_sessions() as parallel_session:
            parallel_session.info["account_id"] = session.info["account_id"]
            create_meeting(
                parallel_session,
                MeetingCreate(
                    title=f"Parallel write {chunk.index}",
                    held_at="2026-10-01T10:00:00Z",
                    source="import",
                ),
            )
            parallel_session.commit()
        return ChunkExtraction()

    analyze_meeting(
        session,
        meeting.id,
        CallableExtractor(extract),
        model_name="concurrent-model",
        target_tokens=1,
    )

    parallel_session = parallel_sessions()
    try:
        titles = parallel_session.query(Meeting.title).all()
        assert ("Parallel write 0",) in titles
        assert ("Parallel write 1",) in titles
    finally:
        parallel_session.close()


def test_analysis_finalization_links_facts_and_persists_stats(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Finalization",
            held_at="2026-10-01T10:00:00Z",
            source="import",
            participants=[{"name": "A", "email": "a@example.com", "attended": True}],
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[
                {"speaker": "A", "start": 0, "end": 2, "text": "Question"},
                {"speaker": "A", "start": 3, "end": 5, "text": "Answer"},
            ]
        ),
    )
    extraction = ChunkExtraction(
        topics=[TopicMention(name="Planning", evidence=[0])],
        new_questions=[{"asker": "A", "text": "When?", "evidence": [0]}],
        answers=[AnswerLink(question_ref="Q1", answerer="A", answer="Today", evidence=[1])],
        action_items=[{"task": "Ship it", "assignee": "A", "evidence": [1]}],
        action_updates=[ActionUpdate(action_ref="A1", status="done", evidence=[1])],
        key_takeaways=["The work is ready."],
    )

    analyze_meeting(
        session,
        meeting.id,
        CallableExtractor(lambda _: extraction),
        model_name="finalizer",
    )

    question = session.query(Question).one()
    action = session.query(ActionItem).one()
    stats = session.query(SpeakerStats).one()
    assert question.status.value == "answered"
    assert question.answer == "Today"
    assert action.status.value == "done"
    assert stats.turns == 2
    assert stats.talk_seconds == 4
    assert meeting.takeaways == ["The work is ready."]


def test_analysis_reuses_cached_successful_run(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Cached analysis",
            held_at="2026-10-01T10:00:00Z",
            source="import",
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[
                {"speaker": "A", "start": 0, "end": 1, "text": "Use SQLite."}
            ]
        ),
    )
    calls = 0

    def extract(_: object) -> ChunkExtraction:
        nonlocal calls
        calls += 1
        return ChunkExtraction(key_takeaways=["Use SQLite"])

    extractor = CallableExtractor(extract)
    first = analyze_meeting(session, meeting.id, extractor, model_name="cache-model")
    second = analyze_meeting(session, meeting.id, extractor, model_name="cache-model")

    assert first.id == second.id
    assert calls == 1
    assert session.query(AnalysisRun).count() == 1


def test_analysis_resumes_from_durable_checkpoint(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Resumable analysis",
            held_at="2026-10-01T10:00:00Z",
            source="import",
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[
                {"speaker": "A", "start": 0, "end": 1, "text": "First chunk"},
                {"speaker": "B", "start": 1, "end": 2, "text": "Second chunk"},
            ]
        ),
    )
    calls = 0

    def fails_after_one(_: object) -> ChunkExtraction:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("temporary provider failure")
        return ChunkExtraction(key_takeaways=["first"])

    with pytest.raises(RuntimeError, match="temporary provider failure"):
        analyze_meeting(
            session,
            meeting.id,
            CallableExtractor(fails_after_one),
            model_name="resume-model",
            target_tokens=1,
        )
    session.commit()

    checkpoint = session.query(AnalysisCheckpoint).one()
    assert checkpoint.cursor == 1
    assert len(checkpoint.extractions) == 1
    failed_run = session.query(AnalysisRun).one()
    assert failed_run.status == "failed"
    assert failed_run.failed_chunks == 1
    assert failed_run.prompt_versions["target_tokens"] == 1
    assert failed_run.warnings

    resumed_session = sessionmaker(
        bind=session.get_bind(), expire_on_commit=False
    )()
    try:
        completed = analyze_meeting(
            resumed_session,
            meeting.id,
            CallableExtractor(lambda _: ChunkExtraction(key_takeaways=["second"])),
            model_name="resume-model",
            target_tokens=1,
        )
        assert completed.status == "succeeded"
        assert completed.chunk_count == 2
        assert resumed_session.query(AnalysisCheckpoint).count() == 0
    finally:
        resumed_session.close()


def test_analysis_retry_limit_is_enforced(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Retry limit",
            held_at="2026-10-01T10:00:00Z",
            source="import",
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[{"speaker": "A", "start": 0, "end": 1, "text": "Retry"}]
        ),
    )
    extractor = CallableExtractor(lambda _: (_ for _ in ()).throw(RuntimeError("failed")))

    with pytest.raises(RuntimeError, match="failed"):
        analyze_meeting(session, meeting.id, extractor, model_name="limited", max_retries=1)
    session.commit()
    with pytest.raises(RuntimeError, match="failed"):
        analyze_meeting(session, meeting.id, extractor, model_name="limited", max_retries=1)
    session.commit()
    with pytest.raises(ConflictError, match="retry limit"):
        analyze_meeting(session, meeting.id, extractor, model_name="limited", max_retries=1)
