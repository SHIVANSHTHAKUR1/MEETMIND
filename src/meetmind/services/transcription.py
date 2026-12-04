"""Audio transcription orchestration and persistence."""

from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from meetmind.api.schemas.transcripts import TranscriptImport, TranscriptSegmentInput
from meetmind.db.models import TranscriptSegment
from meetmind.errors import NotFoundError, ServiceUnavailableError
from meetmind.ingestion.base import AudioTranscriber
from meetmind.services.meetings import get_meeting, import_transcript


def transcribe_meeting(
    session: Session,
    meeting_id: UUID,
    transcriber: AudioTranscriber,
    *,
    audio_root: str,
) -> list[TranscriptSegment]:
    """Transcribe stored meeting audio and persist its validated segments."""

    meeting = get_meeting(session, meeting_id)
    if not meeting.audio_path:
        raise NotFoundError("Meeting audio is not available.")

    root = Path(audio_root).resolve()
    audio_path = (root / meeting.audio_path).resolve()
    if root not in audio_path.parents:
        raise NotFoundError("Meeting audio path is invalid.")
    if not audio_path.is_file():
        raise NotFoundError("Meeting audio file was not found.")

    try:
        transcript = transcriber.transcribe(audio_path, meeting_id=meeting_id)
    except NotImplementedError as exc:
        raise ServiceUnavailableError("Audio transcription is not configured.") from exc
    except RuntimeError as exc:
        raise ServiceUnavailableError(str(exc)) from exc

    request = TranscriptImport(
        segments=[
            TranscriptSegmentInput(
                speaker=segment.speaker,
                start=segment.start,
                end=segment.end,
                text=segment.text,
            )
            for segment in transcript.segments
        ]
    )
    return import_transcript(session, meeting_id, request)
