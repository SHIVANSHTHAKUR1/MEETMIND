"""Meeting and transcript HTTP routes."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from meetmind.api.deps import SessionDependency, require_authenticated_account
from meetmind.api.schemas.agentcall import (
    AgentCallEvent,
    AgentCallEventResponse,
    AgentCallLeaveResponse,
    AgentCallMeetingStart,
    AgentCallStart,
)
from meetmind.api.schemas.emails import EmailDraftResponse, EmailDraftUpdate
from meetmind.api.schemas.jobs import JobResponse
from meetmind.api.schemas.knowledge import KnowledgeResponse
from meetmind.api.schemas.meetings import (
    AttendanceUpdate,
    MeetingCreate,
    MeetingListResponse,
    MeetingResponse,
    ParticipantAttendanceResponse,
    ParticipantCreate,
    ParticipantResponse,
    SpeakerMapUpdate,
)
from meetmind.api.schemas.transcripts import (
    TranscriptImport,
    TranscriptImportResponse,
    TranscriptResponse,
    TranscriptSegmentResponse,
    TranscriptSegmentUpdate,
)
from meetmind.db.models import Meeting, MeetingParticipant, Person, TranscriptSegment
from meetmind.domain.enums import JobType, MeetingSource, MeetingStatus
from meetmind.errors import ConflictError, ServiceUnavailableError
from meetmind.ingestion.audio.storage import audio_extension, audio_path, write_audio
from meetmind.services.agentcall import (
    accept_agentcall_event,
    end_agentcall_call,
    schedule_agentcall_watch,
)
from meetmind.services.delivery import send_approved_email
from meetmind.services.jobs import (
    create_job,
    run_analysis_task,
    run_transcription_task,
)
from meetmind.services.knowledge import get_knowledge
from meetmind.services.meetings import (
    add_meeting_participants,
    apply_speaker_map,
    create_meeting,
    get_meeting,
    import_transcript,
    list_meetings,
    normalize_meeting_datetime,
    update_attendance,
    update_transcript_segment,
)
from meetmind.services.personalization import (
    generate_email_drafts,
    list_email_drafts,
    update_email_draft,
)

router = APIRouter(prefix="/v1", dependencies=[Depends(require_authenticated_account)])


def meeting_response(session: Session, meeting: Meeting) -> MeetingResponse:
    """Build a meeting response including participant attendance."""

    agentcall_joined_at = meeting.agentcall_joined_at
    if agentcall_joined_at is not None and agentcall_joined_at.tzinfo is None:
        agentcall_joined_at = agentcall_joined_at.replace(tzinfo=UTC)
    participants = session.execute(
        select(Person, MeetingParticipant)
        .join(MeetingParticipant, MeetingParticipant.person_id == Person.id)
        .where(
            MeetingParticipant.meeting_id == meeting.id,
            Person.owner_id == meeting.owner_id,
        )
    ).all()
    return MeetingResponse(
        id=meeting.id,
        title=meeting.title,
        agenda=meeting.agenda,
        held_at=normalize_meeting_datetime(meeting.held_at),
        source=meeting.source,
        status=meeting.status,
        language=meeting.language,
        agentcall_joined_at=agentcall_joined_at,
        duration_sec=meeting.duration_sec,
        agentcall_active=(
            meeting.source is MeetingSource.AGENTCALL
            and meeting.external_ref is not None
            and meeting.status
            not in {
                MeetingStatus.TRANSCRIBED,
                MeetingStatus.ANALYZED,
                MeetingStatus.NOTIFIED,
            }
        ),
        participants=[
            ParticipantResponse(
                id=person.id,
                name=person.name,
                email=person.email,
                attended=participant.attended,
            )
            for person, participant in participants
        ],
    )


@router.post("/meetings", response_model=MeetingResponse, status_code=status.HTTP_201_CREATED)
def create(request: MeetingCreate, session: SessionDependency) -> MeetingResponse:
    """Create a meeting and upsert its participants."""

    return meeting_response(session, create_meeting(session, request))


@router.post("/meetings/{meeting_id}/analyze", response_model=JobResponse, status_code=202)
def analyze_route(
    meeting_id: UUID,
    request: Request,
    session: SessionDependency,
    background_tasks: BackgroundTasks,
) -> JobResponse:
    """Queue a meeting analysis job."""

    meeting = get_meeting(session, meeting_id)
    extractor = request.app.state.analysis_extractor
    if extractor is None:
        raise ServiceUnavailableError("No analysis provider is configured.")
    job = create_job(session, JobType.ANALYZE, meeting.id)
    session.commit()
    background_tasks.add_task(
        run_analysis_task,
        request.app.state.session_factory,
        job.id,
        extractor,
        model_name=request.app.state.analysis_model,
        max_retries=request.app.state.settings.max_analysis_retries,
    )
    return JobResponse.model_validate(job, from_attributes=True)


@router.post(
    "/meetings/agentcall",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_and_start_agentcall_route(
    start: AgentCallMeetingStart,
    request: Request,
    session: SessionDependency,
    background_tasks: BackgroundTasks,
) -> JobResponse:
    """Create a meeting internally and start its AgentCall session."""

    meeting = create_meeting(
        session,
        MeetingCreate(
            title=start.title,
            agenda=start.agenda,
            held_at=datetime.now(UTC),
            source=MeetingSource.AGENTCALL,
        ),
    )
    meeting.status = MeetingStatus.TRANSCRIBING
    job = create_job(session, JobType.AGENTCALL_WATCH, meeting.id)
    session.commit()
    background_tasks.add_task(
        schedule_agentcall_watch,
        request.app.state.session_factory,
        job.id,
        meeting.id,
        request.app.state.settings,
        start.meet_url,
        start.bot_name or request.app.state.settings.agentcall_bot_name,
    )
    return JobResponse.model_validate(job, from_attributes=True)


@router.post(
    "/meetings/{meeting_id}/agentcall/events",
    response_model=AgentCallEventResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def agentcall_event_route(
    meeting_id: UUID,
    event: AgentCallEvent,
    session: SessionDependency,
) -> AgentCallEventResponse:
    """Accept a live transcript event from an AgentCall connector."""

    if event.type == "participant":
        from meetmind.services.agentcall import accept_agentcall_participant

        accept_agentcall_participant(session, meeting_id, event.speaker or "Unknown", event.email)
        segment_index = None
    else:
        segment_index = accept_agentcall_event(session, meeting_id, event)
    return AgentCallEventResponse(
        meeting_id=str(meeting_id),
        accepted=True,
        event_type=event.type,
        segment_index=segment_index,
        status="transcribing" if event.type == "transcript" else "transcribed",
    )


@router.post(
    "/meetings/{meeting_id}/agentcall",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_agentcall_route(
    meeting_id: UUID,
    request: Request,
    start: AgentCallStart,
    session: SessionDependency,
    background_tasks: BackgroundTasks,
) -> JobResponse:
    """Start an AgentCall bot and stream its transcript into the meeting."""

    meeting = get_meeting(session, meeting_id)
    meeting.source = MeetingSource.AGENTCALL
    meeting.status = MeetingStatus.TRANSCRIBING
    job = create_job(session, JobType.AGENTCALL_WATCH, meeting_id)
    session.commit()
    background_tasks.add_task(
        schedule_agentcall_watch,
        request.app.state.session_factory,
        job.id,
        meeting_id,
        request.app.state.settings,
        start.meet_url,
        start.bot_name or request.app.state.settings.agentcall_bot_name,
    )
    return JobResponse.model_validate(job, from_attributes=True)


@router.post(
    "/meetings/{meeting_id}/agentcall/leave",
    response_model=AgentCallLeaveResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def leave_agentcall_route(
    meeting_id: UUID,
    request: Request,
    session: SessionDependency,
) -> AgentCallLeaveResponse:
    """Ask the AgentCall bot to leave while retaining collected transcript segments."""

    meeting = get_meeting(session, meeting_id)
    if meeting.source is not MeetingSource.AGENTCALL:
        raise ConflictError("This meeting does not have an AgentCall session.")
    if meeting.status in {
        MeetingStatus.TRANSCRIBED,
        MeetingStatus.ANALYZED,
        MeetingStatus.NOTIFIED,
    }:
        return AgentCallLeaveResponse(meeting_id=str(meeting_id), status="ended")
    if not meeting.external_ref:
        raise ConflictError("AgentCall is still starting; try again once its call is created.")
    end_agentcall_call(request.app.state.settings, meeting.external_ref)
    if meeting.status is MeetingStatus.FAILED:
        segment_count = session.scalar(
            select(func.count()).select_from(TranscriptSegment).where(
                TranscriptSegment.meeting_id == meeting_id
            )
        ) or 0
        if segment_count:
            meeting.status = MeetingStatus.TRANSCRIBED
            meeting.error = None
            if meeting.agentcall_joined_at is not None:
                joined_at = meeting.agentcall_joined_at
                if joined_at.tzinfo is None:
                    joined_at = joined_at.replace(tzinfo=UTC)
                meeting.duration_sec = max(
                    0, int((datetime.now(UTC) - joined_at).total_seconds())
                )
        return AgentCallLeaveResponse(meeting_id=str(meeting_id), status="ended")
    return AgentCallLeaveResponse(meeting_id=str(meeting_id), status="ending")


@router.post("/meetings/{meeting_id}/audio", response_model=JobResponse, status_code=202)
async def audio_upload_route(
    meeting_id: UUID,
    request: Request,
    session: SessionDependency,
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    diarize: bool = False,
) -> JobResponse:
    """Store meeting audio and create a queued transcription job."""

    meeting = get_meeting(session, meeting_id)
    extension = audio_extension(file.filename or "", file.content_type)
    settings = request.app.state.settings
    audio_root = Path(settings.audio_dir)
    destination = audio_path(str(audio_root), meeting_id, extension)

    del diarize
    chunk_size = 1024 * 1024

    def chunks() -> Iterator[bytes]:
        while True:
            chunk = file.file.read(chunk_size)
            if not chunk:
                return
            yield chunk

    write_audio(destination, chunks(), settings.max_upload_mb * 1024 * 1024)
    meeting.audio_path = str(destination.relative_to(audio_root))
    meeting.status = MeetingStatus.TRANSCRIBING
    job = create_job(session, JobType.TRANSCRIBE, meeting_id)
    session.commit()
    transcriber = request.app.state.transcriber
    if transcriber is not None:
        background_tasks.add_task(
            run_transcription_task,
            request.app.state.session_factory,
            job.id,
            transcriber,
            audio_root=str(audio_root),
        )
    return JobResponse.model_validate(job, from_attributes=True)


@router.get("/meetings", response_model=MeetingListResponse)
def list_route(
    session: SessionDependency,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: Annotated[MeetingStatus | None, Query(alias="status")] = None,
    since: datetime | None = None,
) -> MeetingListResponse:
    """List meetings with pagination and optional filters."""

    items, total = list_meetings(
        session, limit=limit, offset=offset, status=status_filter, since=since
    )
    return MeetingListResponse(
        items=[meeting_response(session, item) for item in items], total=total
    )


@router.get("/meetings/{meeting_id}", response_model=MeetingResponse)
def get_route(meeting_id: UUID, session: SessionDependency) -> MeetingResponse:
    """Get one meeting."""

    return meeting_response(session, get_meeting(session, meeting_id))


@router.get("/meetings/{meeting_id}/knowledge", response_model=KnowledgeResponse)
def knowledge_route(meeting_id: UUID, session: SessionDependency) -> KnowledgeResponse:
    """Return persisted knowledge from the latest successful analysis."""

    return get_knowledge(session, meeting_id)


@router.post(
    "/meetings/{meeting_id}/participants", response_model=list[ParticipantResponse]
)
def add_participants_route(
    meeting_id: UUID, participants: list[ParticipantCreate], session: SessionDependency
) -> list[ParticipantResponse]:
    """Add manually identified participants to an existing meeting."""

    rows = add_meeting_participants(session, meeting_id, participants)
    people = {
        person.id: person
        for person in session.scalars(
            select(Person).where(
                Person.owner_id == get_meeting(session, meeting_id).owner_id,
                Person.id.in_([row.person_id for row in rows]),
            )
        )
    }
    return [
        ParticipantResponse(
            id=people[row.person_id].id,
            name=people[row.person_id].name,
            email=people[row.person_id].email,
            attended=row.attended,
        )
        for row in rows
    ]


@router.post(
    "/meetings/{meeting_id}/emails/generate",
    response_model=list[EmailDraftResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
def generate_emails_route(
    meeting_id: UUID, session: SessionDependency
) -> list[EmailDraftResponse]:
    """Generate reviewable drafts without sending email."""

    return [
        EmailDraftResponse.model_validate(row, from_attributes=True)
        for row in generate_email_drafts(session, meeting_id)
    ]


@router.get(
    "/meetings/{meeting_id}/emails",
    response_model=list[EmailDraftResponse],
)
def list_emails_route(
    meeting_id: UUID, session: SessionDependency
) -> list[EmailDraftResponse]:
    """List generated drafts and existing delivery records."""

    return [
        EmailDraftResponse.model_validate(row, from_attributes=True)
        for row in list_email_drafts(session, meeting_id)
    ]


@router.patch(
    "/meetings/{meeting_id}/emails/{delivery_id}",
    response_model=EmailDraftResponse,
)
def update_email_route(
    meeting_id: UUID,
    delivery_id: UUID,
    update: EmailDraftUpdate,
    session: SessionDependency,
) -> EmailDraftResponse:
    """Edit or approve an individual email draft."""

    delivery = update_email_draft(
        session,
        meeting_id,
        delivery_id,
        subject=update.subject,
        body_text=update.body_text,
        body_html=update.body_html,
        approved=update.approved,
    )
    return EmailDraftResponse.model_validate(delivery, from_attributes=True)


@router.post(
    "/meetings/{meeting_id}/emails/{delivery_id}/send",
    response_model=EmailDraftResponse,
)
def send_email_route(
    meeting_id: UUID,
    delivery_id: UUID,
    request: Request,
    session: SessionDependency,
) -> EmailDraftResponse:
    """Send an approved draft through the configured email provider."""

    sender = getattr(request.app.state, "email_sender", None)
    if sender is None:
        raise ServiceUnavailableError(
            "Live email is disabled or no provider is configured. "
            "Set DRY_RUN=false and ENABLE_LIVE_EMAIL_SEND=true, then configure Gmail OAuth or SMTP."
        )
    delivery = send_approved_email(session, meeting_id, delivery_id, sender)
    return EmailDraftResponse.model_validate(delivery, from_attributes=True)


@router.delete("/meetings/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_route(meeting_id: UUID, session: SessionDependency) -> Response:
    """Delete a meeting and its cascaded records."""

    meeting = get_meeting(session, meeting_id)
    session.delete(meeting)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/meetings/{meeting_id}/attendance", response_model=list[ParticipantAttendanceResponse])
def attendance_route(
    meeting_id: UUID, request: AttendanceUpdate, session: SessionDependency
) -> list[ParticipantAttendanceResponse]:
    """Update meeting attendance."""

    participants = update_attendance(
        session, meeting_id, [(str(entry.email), entry.attended) for entry in request.attendance]
    )
    people = {
        person.id: person
        for person in session.scalars(
            select(Person).where(
                Person.owner_id == get_meeting(session, meeting_id).owner_id,
                Person.id.in_([participant.person_id for participant in participants])
            )
        )
    }
    return [
        ParticipantAttendanceResponse(
            email=people[participant.person_id].email,
            attended=participant.attended,
            speaker_label=participant.speaker_label,
        )
        for participant in participants
    ]


@router.put("/meetings/{meeting_id}/speaker-map", response_model=list[TranscriptSegmentResponse])
def speaker_map_route(
    meeting_id: UUID, request: SpeakerMapUpdate, session: SessionDependency
) -> list[TranscriptSegmentResponse]:
    """Apply a speaker-to-participant mapping."""

    segments = apply_speaker_map(session, meeting_id, dict(request.map))
    return [
        TranscriptSegmentResponse(
            id=segment.id,
            idx=segment.idx,
            speaker=segment.speaker_label,
            start=segment.start_sec,
            end=segment.end_sec,
            text=segment.text,
            person_id=segment.person_id,
        )
        for segment in segments
    ]


@router.post(
    "/meetings/{meeting_id}/transcript",
    response_model=TranscriptImportResponse,
    status_code=status.HTTP_201_CREATED,
)
def transcript_import_route(
    meeting_id: UUID, request: TranscriptImport, session: SessionDependency
) -> TranscriptImportResponse:
    """Import and validate a speaker-labelled transcript."""

    segments = import_transcript(session, meeting_id, request)
    return TranscriptImportResponse(segment_count=len(segments))


@router.get("/meetings/{meeting_id}/transcript", response_model=TranscriptResponse)
def transcript_get_route(
    meeting_id: UUID,
    session: SessionDependency,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> TranscriptResponse:
    """Return transcript segments with pagination."""

    get_meeting(session, meeting_id)
    query = select(TranscriptSegment).where(
        TranscriptSegment.meeting_id == meeting_id
    ).order_by(TranscriptSegment.idx)
    segments = session.scalars(query.limit(limit).offset(offset)).all()
    total = session.scalar(
        select(func.count()).select_from(TranscriptSegment).where(
            TranscriptSegment.meeting_id == meeting_id
        )
    ) or 0
    return TranscriptResponse(
        items=[
            TranscriptSegmentResponse(
                id=segment.id,
                idx=segment.idx,
                speaker=segment.speaker_label,
                start=segment.start_sec,
                end=segment.end_sec,
                text=segment.text,
                person_id=segment.person_id,
            )
            for segment in segments
        ],
        total=total,
    )


@router.patch(
    "/meetings/{meeting_id}/transcript/{segment_id}",
    response_model=TranscriptSegmentResponse,
)
def transcript_segment_update_route(
    meeting_id: UUID,
    segment_id: UUID,
    update: TranscriptSegmentUpdate,
    session: SessionDependency,
) -> TranscriptSegmentResponse:
    """Edit a transcript segment before analysis starts."""

    segment = update_transcript_segment(
        session, meeting_id, segment_id, update.text
    )
    return TranscriptSegmentResponse(
        id=segment.id,
        idx=segment.idx,
        speaker=segment.speaker_label,
        start=segment.start_sec,
        end=segment.end_sec,
        text=segment.text,
        person_id=segment.person_id,
    )
