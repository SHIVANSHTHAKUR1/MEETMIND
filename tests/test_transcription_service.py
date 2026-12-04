"""Tests for audio-to-transcript orchestration."""

from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.api.schemas.meetings import MeetingCreate
from meetmind.db.models import Job, TranscriptSegment
from meetmind.domain.enums import JobStatus, JobType, MeetingSource, MeetingStatus
from meetmind.domain.transcript import Transcript
from meetmind.errors import ConflictError, ServiceUnavailableError
from meetmind.ingestion.audio.transcriber import GroqAudioTranscriber
from meetmind.services.jobs import create_job, retry_job, run_job, run_transcription_job
from meetmind.services.meetings import create_meeting


class FakeTranscriber:
    """Deterministic transcription test double."""

    def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
        """Return one transcript segment without reading external services."""

        assert audio_path.is_file()
        return Transcript(
            segments=[
                {
                    "idx": 0,
                    "speaker": "Speaker 1",
                    "start": 0,
                    "end": 1.5,
                    "text": "The meeting is ready.",
                }
            ]
        )


def test_transcription_job_persists_segments(
    session: Session, tmp_path: Path
) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Transcription",
            held_at="2026-10-02T10:00:00Z",
            source=MeetingSource.UPLOAD,
        ),
    )
    audio_root = tmp_path / "audio"
    audio_file = audio_root / "meeting.wav"
    audio_file.parent.mkdir()
    audio_file.write_bytes(b"audio")
    meeting.audio_path = "meeting.wav"
    meeting.status = MeetingStatus.TRANSCRIBING
    job = create_job(session, JobType.TRANSCRIBE, meeting.id)

    completed = run_transcription_job(
        session, job, FakeTranscriber(), audio_root=str(audio_root)
    )

    segment = session.scalar(
        select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id)
    )
    assert segment is not None
    assert segment.text == "The meeting is ready."
    assert meeting.status == MeetingStatus.TRANSCRIBED
    assert completed.status == JobStatus.SUCCEEDED


def test_transcription_job_records_provider_failure(
    session: Session, tmp_path: Path
) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Unavailable transcription",
            held_at="2026-10-02T10:00:00Z",
            source=MeetingSource.UPLOAD,
        ),
    )
    audio_root = tmp_path / "audio"
    audio_root.mkdir()
    (audio_root / "meeting.wav").write_bytes(b"audio")
    meeting.audio_path = "meeting.wav"
    meeting.status = MeetingStatus.TRANSCRIBING
    job = create_job(session, JobType.TRANSCRIBE, meeting.id)

    class FailingTranscriber:
        def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
            raise RuntimeError("provider unavailable")

    with pytest.raises(ServiceUnavailableError, match="provider unavailable"):
        run_transcription_job(
            session, job, FailingTranscriber(), audio_root=str(audio_root)
        )

    refreshed = session.get(Job, job.id)
    assert refreshed is not None
    assert refreshed.status == JobStatus.FAILED
    assert refreshed.error == "provider unavailable"
    assert meeting.status == MeetingStatus.FAILED
    assert meeting.error == "provider unavailable"


def test_job_dispatcher_prevents_duplicate_execution(
    session: Session, tmp_path: Path
) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Duplicate guard",
            held_at="2026-10-02T10:00:00Z",
            source=MeetingSource.UPLOAD,
        ),
    )
    audio_root = tmp_path / "audio"
    audio_root.mkdir()
    (audio_root / "meeting.wav").write_bytes(b"audio")
    meeting.audio_path = "meeting.wav"
    job = create_job(session, JobType.TRANSCRIBE, meeting.id)

    run_job(
        session,
        job,
        transcriber=FakeTranscriber(),
        audio_root=str(audio_root),
    )

    with pytest.raises(ConflictError, match="already succeeded"):
        run_job(
            session,
            job,
            transcriber=FakeTranscriber(),
            audio_root=str(audio_root),
        )


def test_failed_job_can_create_a_new_attempt(session: Session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Retry test",
            held_at="2026-10-01T10:00:00Z",
            source=MeetingSource.IMPORT,
        ),
    )
    job = create_job(session, JobType.TRANSCRIBE, meeting.id)
    job.status = JobStatus.FAILED

    retry = retry_job(session, job.id)

    assert retry.id != job.id
    assert retry.type == JobType.TRANSCRIBE
    assert retry.status == JobStatus.QUEUED


def test_groq_transcriber_maps_timestamped_response(tmp_path: Path) -> None:
    audio_path = tmp_path / "meeting.wav"
    audio_path.write_bytes(b"audio")
    captured: dict[str, object] = {}

    def fake_post(url: str, headers: dict[str, str], body: bytes) -> bytes:
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = body
        return b'{"segments":[{"start":0,"end":1.2,"text":" Hello "},' \
            b'{"start":1.2,"end":2.0,"text":"World"}]}'

    transcript = GroqAudioTranscriber(
        "secret",
        "whisper-large-v3-turbo",
        http_post=fake_post,
    ).transcribe(audio_path, meeting_id=UUID(int=1))

    assert [segment.text for segment in transcript.segments] == ["Hello", "World"]
    assert transcript.segments[1].start == 1.2
    assert "Bearer secret" == captured["headers"]["Authorization"]
    assert b'name="file"' in captured["body"]
