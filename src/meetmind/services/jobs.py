"""Job tracking use cases."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from meetmind.db.models import Job, Meeting
from meetmind.db.session import session_scope
from meetmind.domain.enums import JobStatus, JobType, MeetingStatus
from meetmind.errors import ConflictError, NotFoundError, ServiceUnavailableError
from meetmind.ingestion.base import AudioTranscriber
from meetmind.processing.agent import ChunkExtractor
from meetmind.processing.providers import ProviderError
from meetmind.services.analysis import analyze_meeting
from meetmind.services.meetings import get_meeting
from meetmind.services.personalization import generate_email_drafts
from meetmind.services.transcription import transcribe_meeting


def get_job(session: Session, job_id: UUID) -> Job:
    """Load a job or raise a not-found error."""

    query = select(Job).where(Job.id == job_id)
    account_id = session.info.get("account_id")
    if isinstance(account_id, UUID):
        query = query.join(Meeting, Job.meeting_id == Meeting.id).where(
            Meeting.owner_id == account_id
        )
    job = session.scalar(query)
    if job is None:
        raise NotFoundError("Job not found.")
    return job


def create_job(session: Session, job_type: JobType, meeting_id: UUID | None = None) -> Job:
    """Create a queued job record."""

    job = Job(type=job_type, status=JobStatus.QUEUED, meeting_id=meeting_id)
    session.add(job)
    session.flush()
    return job


def _claim_job(session: Session, job: Job) -> None:
    """Atomically claim a queued job for one worker."""

    if job.status is not JobStatus.QUEUED:
        raise ConflictError(f"Job is already {job.status.value}.")
    job.status = JobStatus.RUNNING
    job.progress = 10
    job.started_at = datetime.now(UTC)
    session.flush()


def retry_job(session: Session, job_id: UUID) -> Job:
    """Create a fresh queued attempt for a failed job."""

    previous = get_job(session, job_id)
    if previous.status is not JobStatus.FAILED:
        raise ConflictError("Only failed jobs can be retried.")
    return create_job(session, previous.type, previous.meeting_id)


def run_job(
    session: Session,
    job: Job,
    *,
    extractor: ChunkExtractor | None = None,
    transcriber: AudioTranscriber | None = None,
    model_name: str | None = None,
    audio_root: str | None = None,
    max_retries: int = 3,
) -> Job:
    """Dispatch one queued job to its typed service implementation."""

    if job.type is JobType.ANALYZE:
        if extractor is None or model_name is None:
            raise ServiceUnavailableError("Analysis dependencies are not configured.")
        return run_analysis_job(
            session,
            job,
            extractor,
            model_name=model_name,
            max_retries=max_retries,
        )
    if job.type is JobType.TRANSCRIBE:
        if transcriber is None or audio_root is None:
            raise ServiceUnavailableError("Transcription dependencies are not configured.")
        return run_transcription_job(session, job, transcriber, audio_root=audio_root)
    raise ServiceUnavailableError(f"Job type {job.type.value} is not implemented.")


def run_analysis_job(
    session: Session,
    job: Job,
    extractor: ChunkExtractor,
    *,
    model_name: str,
    max_retries: int = 3,
) -> Job:
    """Run a tracked analysis job synchronously and persist its final status."""

    _claim_job(session, job)
    session.flush()
    try:
        if job.meeting_id is None:
            raise ValueError("Analysis job requires a meeting.")
        analyze_meeting(
            session,
            job.meeting_id,
            extractor,
            model_name=model_name,
            max_retries=max_retries,
        )
    except Exception as exc:
        job.status = JobStatus.FAILED
        job.error = str(exc)
        job.progress = 100
        job.finished_at = datetime.now(UTC)
        session.flush()
        if job.meeting_id is not None:
            meeting = get_meeting(session, job.meeting_id)
            meeting.status = MeetingStatus.FAILED
            meeting.error = str(exc)
        session.flush()
        if isinstance(exc, ProviderError):
            return job
        raise
    job.status = JobStatus.SUCCEEDED
    job.progress = 100
    job.finished_at = datetime.now(UTC)
    session.flush()
    return job


def run_transcription_job(
    session: Session,
    job: Job,
    transcriber: AudioTranscriber,
    *,
    audio_root: str,
) -> Job:
    """Run a tracked transcription job and persist its final status."""

    _claim_job(session, job)
    session.flush()
    try:
        if job.meeting_id is None:
            raise ValueError("Transcription job requires a meeting.")
        transcribe_meeting(
            session,
            job.meeting_id,
            transcriber,
            audio_root=audio_root,
        )
    except Exception as exc:
        if job.meeting_id is not None:
            meeting = get_meeting(session, job.meeting_id)
            meeting.status = MeetingStatus.FAILED
            meeting.error = str(exc)
        job.status = JobStatus.FAILED
        job.error = str(exc)
        job.progress = 100
        job.finished_at = datetime.now(UTC)
        session.flush()
        raise
    job.status = JobStatus.SUCCEEDED
    job.progress = 100
    job.finished_at = datetime.now(UTC)
    session.flush()
    return job


def run_transcription_task(
    session_factory: sessionmaker[Session],
    job_id: UUID,
    transcriber: AudioTranscriber,
    *,
    audio_root: str,
) -> None:
    """Execute one transcription job in an isolated background session."""

    with session_scope(session_factory) as session:
        job = get_job(session, job_id)
        run_job(
            session,
            job,
            transcriber=transcriber,
            audio_root=audio_root,
        )


def run_analysis_task(
    session_factory: sessionmaker[Session],
    job_id: UUID,
    extractor: ChunkExtractor,
    *,
    model_name: str,
    max_retries: int = 3,
) -> None:
    """Execute an analysis job and generate drafts in an isolated session."""

    with session_scope(session_factory) as session:
        job = get_job(session, job_id)
        try:
            completed = run_job(
                session,
                job,
                extractor=extractor,
                model_name=model_name,
                max_retries=max_retries,
            )
            if (
                completed.status is JobStatus.SUCCEEDED
                and completed.meeting_id is not None
            ):
                generate_email_drafts(session, completed.meeting_id)
        except Exception:
            session.commit()
            raise
