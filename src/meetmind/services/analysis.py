"""Meeting analysis orchestration and persistence."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from meetmind.db.models import (
    ActionItem,
    AnalysisCheckpoint,
    AnalysisRun,
    Contribution,
    Decision,
    DecisionParticipant,
    Issue,
    Meeting,
    MeetingParticipant,
    Person,
    Question,
    SpeakerStats,
    Topic,
    TranscriptSegment,
)
from meetmind.domain.enums import ActionStatus, MeetingStatus, QuestionStatus
from meetmind.domain.extraction import ChunkExtraction
from meetmind.domain.transcript import Transcript
from meetmind.domain.transcript import TranscriptSegment as DomainSegment
from meetmind.errors import ConflictError, NotFoundError
from meetmind.processing.agent import ChunkExtractor, merge_extractions, run_extraction


def _now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(UTC)


def _transcript_for_meeting(session: Session, meeting_id: UUID) -> Transcript:
    rows = session.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting_id)
        .order_by(TranscriptSegment.idx)
    ).all()
    if not rows:
        raise NotFoundError("Meeting has no transcript.")
    return Transcript(
        segments=[
            DomainSegment(
                idx=row.idx,
                speaker=row.speaker_label,
                start=row.start_sec,
                end=row.end_sec,
                text=row.text,
            )
            for row in rows
        ]
    )


def _transcript_hash(transcript: Transcript) -> str:
    """Return a stable hash for the validated transcript content."""

    payload = transcript.model_dump(mode="json")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return sha256(canonical).hexdigest()


def _cached_run(
    session: Session, meeting_id: UUID, model_name: str, transcript_hash: str
) -> AnalysisRun | None:
    """Find a successful analysis run for the same transcript and model."""

    runs = session.scalars(
        select(AnalysisRun)
        .where(
            AnalysisRun.meeting_id == meeting_id,
            AnalysisRun.model_name == model_name,
            AnalysisRun.status == "succeeded",
        )
        .order_by(AnalysisRun.created_at.desc())
    ).all()
    for run in runs:
        if run.prompt_versions.get("transcript_hash") == transcript_hash:
            return run
    return None


def _resumable_run(
    session: Session,
    meeting_id: UUID,
    model_name: str,
    transcript_hash: str,
    target_tokens: int,
) -> tuple[AnalysisRun, AnalysisCheckpoint] | None:
    """Find the newest incomplete run with a compatible checkpoint."""

    runs = session.scalars(
        select(AnalysisRun)
        .where(
            AnalysisRun.meeting_id == meeting_id,
            AnalysisRun.model_name == model_name,
            AnalysisRun.status.in_(("running", "failed")),
        )
        .order_by(AnalysisRun.created_at.desc())
    ).all()
    for run in runs:
        if (
            run.prompt_versions.get("transcript_hash") != transcript_hash
            or run.prompt_versions.get("target_tokens") != target_tokens
        ):
            continue
        checkpoint = session.scalar(
            select(AnalysisCheckpoint).where(AnalysisCheckpoint.run_id == run.id)
        )
        if checkpoint is not None:
            return run, checkpoint
    return None


def _delete_checkpoint(session: Session, run_id: UUID) -> None:
    """Delete transient checkpoint state after a successful finalization."""

    session.execute(delete(AnalysisCheckpoint).where(AnalysisCheckpoint.run_id == run_id))


def _clear_previous_results(session: Session, meeting_id: UUID) -> None:
    """Remove materialized analysis results before a fresh run."""

    decision_ids = select(Decision.id).where(Decision.meeting_id == meeting_id)
    session.execute(
        delete(DecisionParticipant).where(DecisionParticipant.decision_id.in_(decision_ids))
    )
    session.execute(delete(SpeakerStats).where(SpeakerStats.meeting_id == meeting_id))
    for model in (Topic, Question, Decision, ActionItem, Issue, Contribution):
        session.execute(delete(model).where(model.meeting_id == meeting_id))


def _clear_run_results(session: Session, run_id: UUID) -> None:
    """Remove outputs for one run before idempotent materialization."""

    decision_ids = select(Decision.id).where(Decision.run_id == run_id)
    session.execute(
        delete(DecisionParticipant).where(DecisionParticipant.decision_id.in_(decision_ids))
    )
    for model in (Topic, Question, Decision, ActionItem, Issue, Contribution):
        session.execute(delete(model).where(model.run_id == run_id))


def _overview(extraction: ChunkExtraction) -> str | None:
    """Build a bounded deterministic overview from finalized facts."""

    parts = extraction.key_takeaways[:3]
    if not parts and extraction.decisions:
        parts = [decision.text for decision in extraction.decisions[:2]]
    if not parts and extraction.topics:
        parts = ["Topics discussed: " + ", ".join(topic.name for topic in extraction.topics[:5])]
    overview = " ".join(part.strip() for part in parts if part.strip())
    return overview[:1000] or None


def _persist_speaker_stats(
    session: Session, meeting_id: UUID, transcript: Transcript
) -> None:
    """Persist deterministic turn counts and talk time by speaker."""

    stats: dict[str, tuple[int, float]] = {}
    for segment in transcript.segments:
        turns, seconds = stats.get(segment.speaker, (0, 0.0))
        stats[segment.speaker] = (
            turns + 1,
            seconds + max(0.0, segment.end - segment.start),
        )
    people = {
        person.name.casefold(): person.id
        for person in session.scalars(
            select(Person)
            .join(MeetingParticipant, MeetingParticipant.person_id == Person.id)
            .where(MeetingParticipant.meeting_id == meeting_id)
        )
    }
    for speaker, (turns, seconds) in stats.items():
        person_id = people.get(speaker.casefold())
        session.add(
            SpeakerStats(
                meeting_id=meeting_id,
                person_id=person_id,
                speaker_label=None if person_id else speaker,
                turns=turns,
                talk_seconds=round(seconds, 3),
            )
        )


def _persist_extraction(
    session: Session,
    meeting_id: UUID,
    run_id: UUID,
    extraction: ChunkExtraction,
) -> None:
    """Persist one finalized extraction with linked answers and updates."""

    participant_people = session.scalars(
        select(Person)
        .join(MeetingParticipant, MeetingParticipant.person_id == Person.id)
        .where(MeetingParticipant.meeting_id == meeting_id)
    ).all()
    topics: list[Topic] = []
    for topic in extraction.topics:
        topic_row = Topic(
                meeting_id=meeting_id,
                run_id=run_id,
                name=topic.name,
                first_segment_idx=min(topic.evidence) if topic.evidence else 0,
                order=len(topics),
            )
        session.add(topic_row)
        topics.append(topic_row)
    topic_by_name = {topic.name.casefold(): topic for topic in topics}
    questions: list[Question] = []
    for question in extraction.new_questions:
        question_row = Question(
                meeting_id=meeting_id,
                run_id=run_id,
                asked_by_raw=question.asker,
                question=question.text,
                status=QuestionStatus.OPEN,
                evidence=question.evidence,
            )
        session.add(question_row)
        questions.append(question_row)
    session.flush()
    question_by_ref = {f"Q{index}": row for index, row in enumerate(questions, 1)}
    action_rows: list[ActionItem] = []
    for decision in extraction.decisions:
        linked_topic = (
            topic_by_name.get(decision.topic.casefold())
            if decision.topic is not None
            else None
        )
        decision_row = Decision(
                meeting_id=meeting_id,
                run_id=run_id,
                topic_id=linked_topic.id if linked_topic is not None else None,
                text=decision.text,
                evidence=decision.evidence,
            )
        session.add(decision_row)
        session.flush()
        for affected in decision.affected:
            person = next(
                (
                    candidate
                    for candidate in participant_people
                    if candidate.name.casefold() == affected.casefold()
                ),
                None,
            )
            if person is not None:
                session.add(
                    DecisionParticipant(decision_id=decision_row.id, person_id=person.id)
                )
    for action in extraction.action_items:
        action_row = ActionItem(
                meeting_id=meeting_id,
                run_id=run_id,
                task=action.task,
                assignee_raw=action.assignee,
                deadline_text=action.deadline_text,
                status=ActionStatus.PENDING,
                needs_review=action.deadline_text is not None,
                evidence=action.evidence,
            )
        session.add(action_row)
        action_rows.append(action_row)
    session.flush()
    for answer in extraction.answers:
        answer_target = question_by_ref.get(answer.question_ref.upper())
        if answer_target is not None:
            answer_target.answer = answer.answer
            answer_target.answered_by_raw = answer.answerer
            answer_target.status = QuestionStatus.ANSWERED
            answer_target.evidence = sorted(
                set(answer_target.evidence).union(answer.evidence)
            )
    for update in extraction.action_updates:
        if not update.action_ref.upper().startswith("A"):
            continue
        try:
            action_index = int(update.action_ref[1:]) - 1
        except ValueError:
            continue
        if not 0 <= action_index < len(action_rows):
            continue
        action_row = action_rows[action_index]
        if update.assignee is not None:
            action_row.assignee_raw = update.assignee
        if update.deadline_text is not None:
            action_row.deadline_text = update.deadline_text
            action_row.needs_review = True
        if update.status is not None:
            action_row.status = ActionStatus(update.status)
        action_row.evidence = sorted(set(action_row.evidence).union(update.evidence))
    for issue in extraction.unresolved_issues:
        session.add(
            Issue(
                meeting_id=meeting_id,
                run_id=run_id,
                text=issue.text,
                evidence=issue.evidence,
            )
        )
    for contribution in extraction.contributions:
        person = next(
            (
                candidate
                for candidate in participant_people
                if candidate.name.casefold() == contribution.person.casefold()
            ),
            None,
        )
        session.add(
            Contribution(
                meeting_id=meeting_id,
                run_id=run_id,
                person_id=person.id if person is not None else None,
                point=contribution.point,
                evidence=contribution.evidence,
            )
        )


def analyze_meeting(
    session: Session,
    meeting_id: UUID,
    extractor: ChunkExtractor,
    *,
    model_name: str,
    target_tokens: int = 2_000,
    max_retries: int = 3,
) -> AnalysisRun:
    """Extract, validate, and persist structured results for a meeting."""

    meeting = session.get(Meeting, meeting_id)
    if meeting is None:
        raise NotFoundError("Meeting not found.")
    transcript = _transcript_for_meeting(session, meeting_id)
    transcript_hash = _transcript_hash(transcript)
    cached = _cached_run(session, meeting_id, model_name, transcript_hash)
    if cached is not None:
        _delete_checkpoint(session, cached.id)
        meeting.status = MeetingStatus.ANALYZED
        meeting.latest_run_id = cached.id
        session.flush()
        return cached
    meeting.status = MeetingStatus.ANALYZING
    resumable = _resumable_run(
        session, meeting_id, model_name, transcript_hash, target_tokens
    )
    if resumable is not None and resumable[0].retry_count >= max_retries:
        raise ConflictError("Analysis retry limit has been exhausted.")
    if resumable is None:
        _clear_previous_results(session, meeting_id)
        run = AnalysisRun(
            meeting_id=meeting_id,
            status="running",
            model_name=model_name,
            prompt_versions={
                "extraction": "v1",
                "transcript_hash": transcript_hash,
                "target_tokens": target_tokens,
                "max_retries": max_retries,
            },
            started_at=_now(),
        )
        session.add(run)
        session.flush()
        checkpoint = AnalysisCheckpoint(run_id=run.id, cursor=0, extractions=[])
        session.add(checkpoint)
        session.flush()
    else:
        run, checkpoint = resumable
        run.retry_count += 1
        run.status = "running"
        run.finished_at = None
        session.flush()
    session.commit()

    def save_checkpoint(cursor: int, extractions: list[ChunkExtraction]) -> None:
        """Persist one completed chunk and its validated extraction state."""

        checkpoint.cursor = cursor
        checkpoint.extractions = [
            extraction.model_dump(mode="json") for extraction in extractions
        ]
        session.flush()
        session.commit()

    try:
        extractions = run_extraction(
            transcript,
            extractor,
            target_tokens=target_tokens,
            start_cursor=checkpoint.cursor,
            prior_extractions=[
                ChunkExtraction.model_validate(item) for item in checkpoint.extractions
            ],
            checkpoint=save_checkpoint,
        )
    except Exception:
        run.status = "failed"
        run.failed_chunks += 1
        run.warnings = [*run.warnings, "Analysis interrupted; checkpoint retained for retry."]
        run.finished_at = _now()
        session.flush()
        raise
    _clear_run_results(session, run.id)
    finalized = merge_extractions(extractions)
    _persist_extraction(session, meeting_id, run.id, finalized)
    session.execute(delete(SpeakerStats).where(SpeakerStats.meeting_id == meeting_id))
    _persist_speaker_stats(session, meeting_id, transcript)
    meeting.overview = _overview(finalized)
    meeting.takeaways = finalized.key_takeaways[:3]
    run.status = "succeeded"
    run.chunk_count = len(extractions)
    run.finished_at = _now()
    meeting.status = MeetingStatus.ANALYZED
    meeting.latest_run_id = run.id
    _delete_checkpoint(session, run.id)
    session.flush()
    return run
