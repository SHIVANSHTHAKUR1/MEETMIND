"""AgentCall live meeting and transcript integration."""

import asyncio
import json
from datetime import UTC, datetime
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from meetmind.api.schemas.agentcall import AgentCallEvent
from meetmind.config import Settings
from meetmind.db.models import MeetingParticipant, Person, TranscriptSegment
from meetmind.domain.enums import AttendanceSource, JobStatus, MeetingStatus
from meetmind.errors import ConflictError, ServiceUnavailableError
from meetmind.services.jobs import get_job
from meetmind.services.meetings import get_meeting


def accept_agentcall_event(
    session: Session, meeting_id: UUID, event: AgentCallEvent
) -> int | None:
    """Persist one live event and return its transcript index."""

    meeting = get_meeting(session, meeting_id)
    if meeting.status is MeetingStatus.ANALYZED:
        raise ConflictError("Cannot append AgentCall events after analysis.")
    if event.type == "ended":
        meeting.status = MeetingStatus.TRANSCRIBED
        meeting.error = None
        return None
    if event.speaker is None or event.start is None or event.end is None or event.text is None:
        raise ConflictError("Transcript AgentCall events require speaker, start, end, and text.")
    if event.end <= event.start:
        raise ConflictError("AgentCall event end must be greater than start.")
    last = session.scalar(
        select(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting_id)
        .order_by(TranscriptSegment.idx.desc())
    )
    if last is not None and event.start < last.end_sec:
        raise ConflictError("AgentCall events must arrive in chronological order.")
    index = (last.idx + 1) if last is not None else 0
    session.add(
        TranscriptSegment(
            meeting_id=meeting_id,
            idx=index,
            speaker_label=event.speaker,
            start_sec=event.start,
            end_sec=event.end,
            text=event.text,
        )
    )
    meeting.status = MeetingStatus.TRANSCRIBING
    return index


def accept_agentcall_participant(
    session: Session, meeting_id: UUID, name: str, email: str | None
) -> None:
    """Persist an AgentCall participant when a usable email is available."""

    meeting = get_meeting(session, meeting_id)
    if not email or "@" not in email:
        return
    normalized = email.strip().lower()
    person = session.scalar(
        select(Person).where(
            Person.owner_id == meeting.owner_id,
            Person.email == normalized,
        )
    )
    if person is None:
        person = Person(owner_id=meeting.owner_id, name=name[:200], email=normalized)
        session.add(person)
        session.flush()
    link = session.get(MeetingParticipant, (meeting_id, person.id))
    if link is None:
        session.add(
            MeetingParticipant(
                meeting_id=meeting_id,
                person_id=person.id,
                attended=True,
                attendance_source=AttendanceSource.INFERRED,
            )
        )
    else:
        link.attended = True
        link.attendance_source = AttendanceSource.INFERRED


def _create_call(settings: Settings, meet_url: str, bot_name: str) -> dict[str, object]:
    """Create an AgentCall session through its documented REST API."""

    if not settings.agentcall_api_key:
        raise ServiceUnavailableError("AGENTCALL_API_KEY is not configured.")
    payload = json.dumps(
        {
            "meet_url": meet_url,
            "bot_name": bot_name,
            "mode": "audio",
            "voice_strategy": "direct",
            "transcription": True,
        }
    ).encode()
    request = Request(
        f"{settings.agentcall_api_url.rstrip('/')}/v1/calls",
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.agentcall_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read())
    except Exception as exc:
        raise ServiceUnavailableError("AgentCall session could not be created.") from exc
    if not isinstance(result, dict) or not result.get("call_id") or not result.get("ws_url"):
        raise ServiceUnavailableError("AgentCall returned an invalid call response.")
    return result


def end_agentcall_call(settings: Settings, call_id: str) -> None:
    """Ask AgentCall to remove its bot from the active meeting."""

    if not settings.agentcall_api_key:
        raise ServiceUnavailableError("AGENTCALL_API_KEY is not configured.")
    request = Request(
        f"{settings.agentcall_api_url.rstrip('/')}/v1/calls/{quote(call_id, safe='')}",
        headers={"Authorization": f"Bearer {settings.agentcall_api_key}"},
        method="DELETE",
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read())
    except HTTPError as exc:
        if exc.code == 409:
            return
        raise ServiceUnavailableError(
            "AgentCall could not be asked to leave the meeting."
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ServiceUnavailableError(
            "AgentCall could not be asked to leave the meeting."
        ) from exc
    if not isinstance(result, dict) or result.get("status") != "ended":
        raise ServiceUnavailableError("AgentCall returned an invalid leave response.")


def _record_agentcall_joined(
    session_factory: sessionmaker[Session], job_id: UUID, meeting_id: UUID
) -> None:
    """Persist the first confirmed bot-joined timestamp and update job progress."""

    with session_factory() as session:
        meeting = get_meeting(session, meeting_id)
        if meeting.agentcall_joined_at is None:
            meeting.agentcall_joined_at = datetime.now(UTC)
        job = get_job(session, job_id)
        job.progress = max(job.progress, 50)
        session.commit()


async def run_agentcall_watch(
    session_factory: sessionmaker[Session],
    job_id: UUID,
    meeting_id: UUID,
    settings: Settings,
    meet_url: str,
    bot_name: str,
) -> None:
    """Join an AgentCall session and forward final transcript events."""

    try:
        try:
            import websockets
        except ImportError as exc:
            raise ServiceUnavailableError(
                "Install the AgentCall extra with: pip install -e .[agentcall]"
            ) from exc
        with session_factory() as session:
            job = get_job(session, job_id)
            job.status = JobStatus.RUNNING
            job.progress = 10
            session.commit()
        call = _create_call(settings, meet_url, bot_name)
        call_id = str(call["call_id"])
        with session_factory() as session:
            meeting = get_meeting(session, meeting_id)
            meeting.external_ref = call_id
            job = get_job(session, job_id)
            job.progress = max(job.progress, 25)
            session.commit()
        parsed_ws_url = urlparse(str(call["ws_url"]).replace("https://", "wss://", 1))
        query = dict(parse_qsl(parsed_ws_url.query))
        query["api_key"] = settings.agentcall_api_key or ""
        ws_url = urlunparse(parsed_ws_url._replace(query=urlencode(query)))
        started_at: datetime | None = None
        async with websockets.connect(ws_url) as socket:
            async for raw in socket:
                event = json.loads(raw)
                event_type = event.get("event", event.get("type", ""))
                if event_type == "call.bot_ready" or (
                    event_type == "call.state" and event.get("status") == "bot_ready"
                ):
                    _record_agentcall_joined(session_factory, job_id, meeting_id)
                    continue
                if event_type == "participant.joined":
                    participant = event.get("participant", {})
                    if isinstance(participant, dict):
                        with session_factory() as session:
                            accept_agentcall_participant(
                                session,
                                meeting_id,
                                str(participant.get("name", "Unknown")),
                                participant.get("email"),
                            )
                            session.commit()
                    continue
                if event_type == "transcript.final":
                    timestamp = event.get("timestamp")
                    event_at = (
                        datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                        if timestamp else datetime.now(UTC)
                    )
                    if event_at.tzinfo is None:
                        event_at = event_at.replace(tzinfo=UTC)
                    if started_at is None:
                        started_at = event_at
                    start = max(0.0, (event_at - started_at).total_seconds())
                    speaker = event.get("speaker", {})
                    speaker_name = (
                        speaker.get("name", "Unknown")
                        if isinstance(speaker, dict)
                        else str(speaker or "Unknown")
                    )
                    text = str(event.get("text", "")).strip()
                    if text:
                        with session_factory() as session:
                            accept_agentcall_event(
                                session,
                                meeting_id,
                                AgentCallEvent(
                                    type="transcript",
                                    speaker=speaker_name,
                                    start=max(0.0, start),
                                    end=max(0.1, start + 0.1),
                                    text=text,
                                ),
                            )
                            session.commit()
                elif event_type == "call.ended":
                    with session_factory() as session:
                        meeting = get_meeting(session, meeting_id)
                        accept_agentcall_event(session, meeting_id, AgentCallEvent(type="ended"))
                        if meeting.agentcall_joined_at is not None:
                            joined_at = meeting.agentcall_joined_at
                            if joined_at.tzinfo is None:
                                joined_at = joined_at.replace(tzinfo=UTC)
                            meeting.duration_sec = max(
                                0,
                                int((datetime.now(UTC) - joined_at).total_seconds()),
                            )
                        session.commit()
                    break
    except Exception as exc:
        with session_factory() as session:
            job = get_job(session, job_id)
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.progress = 100
            job.finished_at = datetime.now(UTC)
            meeting = get_meeting(session, meeting_id)
            meeting.status = MeetingStatus.FAILED
            meeting.error = str(exc)
            session.commit()
        return
    with session_factory() as session:
        job = get_job(session, job_id)
        job.status = JobStatus.SUCCEEDED
        job.progress = 100
        job.finished_at = datetime.now(UTC)
        session.commit()


def schedule_agentcall_watch(
    session_factory: sessionmaker[Session],
    job_id: UUID,
    meeting_id: UUID,
    settings: Settings,
    meet_url: str,
    bot_name: str,
) -> None:
    """Run the asynchronous AgentCall watcher from a background task."""

    asyncio.run(
        run_agentcall_watch(
            session_factory, job_id, meeting_id, settings, meet_url, bot_name
        )
    )
