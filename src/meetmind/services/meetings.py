"""Meeting and transcript use cases."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from meetmind.api.schemas.meetings import MeetingCreate, ParticipantCreate
from meetmind.api.schemas.transcripts import TranscriptImport
from meetmind.db.models import (
    Meeting,
    MeetingParticipant,
    Person,
    TranscriptSegment,
)
from meetmind.domain.enums import AttendanceSource, MeetingStatus
from meetmind.domain.transcript import Transcript
from meetmind.errors import (
    ConflictError,
    NotFoundError,
    TranscriptInvalidError,
)
from meetmind.services.ownership import account_id_for_session


def normalize_email(email: str) -> str:
    """Normalize an identity email for stable lookup."""

    return email.strip().lower()


def normalize_meeting_datetime(value: datetime) -> datetime:
    """Normalize a meeting timestamp to timezone-aware UTC."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def get_meeting(session: Session, meeting_id: UUID) -> Meeting:
    """Load a meeting or raise a documented not-found error."""

    query = select(Meeting).where(Meeting.id == meeting_id)
    account_id = session.info.get("account_id")
    if isinstance(account_id, UUID):
        query = query.where(Meeting.owner_id == account_id)
    meeting = session.scalar(query)
    if meeting is None:
        raise NotFoundError("Meeting not found.")
    return meeting


def create_meeting(session: Session, request: MeetingCreate) -> Meeting:
    """Create a meeting and upsert its participants by email."""

    meeting = Meeting(
        owner_id=account_id_for_session(session),
        title=request.title,
        agenda=request.agenda,
        held_at=normalize_meeting_datetime(request.held_at),
        source=request.source,
        status=MeetingStatus.CREATED,
    )
    session.add(meeting)
    session.flush()
    for participant in request.participants:
        email = normalize_email(str(participant.email))
        person = session.scalar(
            select(Person).where(
                Person.owner_id == meeting.owner_id,
                Person.email == email,
            )
        )
        if person is None:
            person = Person(
                owner_id=meeting.owner_id, name=participant.name, email=email
            )
            session.add(person)
            session.flush()
        session.add(
            MeetingParticipant(
                meeting_id=meeting.id,
                person_id=person.id,
                attended=participant.attended,
                attendance_source=AttendanceSource.MANUAL,
            )
        )
    session.flush()
    return meeting


def add_meeting_participants(
    session: Session, meeting_id: UUID, participants: list[ParticipantCreate]
) -> list[MeetingParticipant]:
    """Add or update manually supplied meeting participants."""

    meeting = get_meeting(session, meeting_id)
    result: list[MeetingParticipant] = []
    for entry in participants:
        email = normalize_email(str(entry.email))
        person = session.scalar(
            select(Person).where(
                Person.owner_id == meeting.owner_id,
                Person.email == email,
            )
        )
        if person is None:
            person = Person(owner_id=meeting.owner_id, name=entry.name, email=email)
            session.add(person)
            session.flush()
        participant = session.get(MeetingParticipant, (meeting_id, person.id))
        if participant is None:
            participant = MeetingParticipant(
                meeting_id=meeting_id, person_id=person.id,
                attended=entry.attended, attendance_source=AttendanceSource.MANUAL,
            )
            session.add(participant)
        else:
            participant.attended = entry.attended
            participant.attendance_source = AttendanceSource.MANUAL
        result.append(participant)
    session.flush()
    return result


def import_transcript(
    session: Session, meeting_id: UUID, request: TranscriptImport
) -> list[TranscriptSegment]:
    """Validate and persist an imported transcript for a meeting."""

    meeting = get_meeting(session, meeting_id)
    try:
        transcript = Transcript.model_validate(
            {
                "segments": [
                    {
                        "idx": index,
                        "speaker": segment.speaker,
                        "start": segment.start,
                        "end": segment.end,
                        "text": segment.text,
                    }
                    for index, segment in enumerate(request.segments)
                ]
            }
        )
    except ValueError as exc:
        raise TranscriptInvalidError("Transcript failed validation.") from exc

    people = {
        person.email: person
        for person in session.scalars(
            select(Person)
            .join(MeetingParticipant, MeetingParticipant.person_id == Person.id)
            .where(MeetingParticipant.meeting_id == meeting_id)
        )
    }
    existing = session.scalars(
        select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting_id)
    ).all()
    for existing_segment in existing:
        session.delete(existing_segment)
    persisted: list[TranscriptSegment] = []
    for segment in transcript.segments:
        person = people.get(normalize_email(segment.speaker))
        if person is None:
            person = next(
                (
                    candidate
                    for candidate in people.values()
                    if candidate.name.casefold() == segment.speaker.casefold()
                ),
                None,
            )
        row = TranscriptSegment(
            meeting_id=meeting_id,
            idx=segment.idx,
            speaker_label=segment.speaker,
            person_id=person.id if person else None,
            start_sec=segment.start,
            end_sec=segment.end,
            text=segment.text,
        )
        session.add(row)
        persisted.append(row)
        if person:
            participant = session.get(MeetingParticipant, (meeting_id, person.id))
            if participant and not participant.attended:
                participant.attended = True
                participant.attendance_source = AttendanceSource.INFERRED
    meeting.status = MeetingStatus.TRANSCRIBED
    meeting.error = None
    session.flush()
    return persisted


def update_transcript_segment(
    session: Session,
    meeting_id: UUID,
    segment_id: UUID,
    text: str,
) -> TranscriptSegment:
    """Update transcript text before analysis begins."""

    meeting = get_meeting(session, meeting_id)
    if meeting.status in {
        MeetingStatus.ANALYZING,
        MeetingStatus.ANALYZED,
        MeetingStatus.NOTIFIED,
    }:
        raise ConflictError("Transcript segments cannot be edited after analysis starts.")
    segment = session.scalar(
        select(TranscriptSegment).where(
            TranscriptSegment.id == segment_id,
            TranscriptSegment.meeting_id == meeting_id,
        )
    )
    if segment is None:
        raise NotFoundError("Transcript segment not found.")
    segment.text = text
    session.flush()
    return segment


def update_attendance(
    session: Session, meeting_id: UUID, attendance: list[tuple[str, bool]]
) -> list[MeetingParticipant]:
    """Update attendance flags for meeting participants."""

    get_meeting(session, meeting_id)
    participants = {
        person.email: participant
        for person, participant in session.execute(
            select(Person, MeetingParticipant)
            .join(MeetingParticipant, MeetingParticipant.person_id == Person.id)
            .where(MeetingParticipant.meeting_id == meeting_id)
        )
    }
    for email, attended in attendance:
        participant = participants.get(normalize_email(email))
        if participant is None:
            raise NotFoundError(f"Participant {email} is not registered for this meeting.")
        participant.attended = attended
        participant.attendance_source = AttendanceSource.MANUAL
    return list(participants.values())


def apply_speaker_map(
    session: Session, meeting_id: UUID, mapping: dict[str, str]
) -> list[TranscriptSegment]:
    """Apply participant mappings to imported transcript segments."""

    get_meeting(session, meeting_id)
    segments = session.scalars(
        select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting_id)
    ).all()
    if not segments:
        raise ConflictError("A transcript is required before applying a speaker map.")
    people = {
        person.email: person
        for person in session.scalars(
            select(Person)
            .join(MeetingParticipant)
            .where(MeetingParticipant.meeting_id == meeting_id)
        )
    }
    normalized_map = {label: normalize_email(email) for label, email in mapping.items()}
    for segment in segments:
        email = normalized_map.get(segment.speaker_label)
        if email is None or email not in people:
            raise NotFoundError(
                f"Mapped participant for speaker {segment.speaker_label} was not found."
            )
        segment.person_id = people[email].id
    return list(segments)


def list_meetings(
    session: Session,
    *,
    limit: int,
    offset: int,
    status: MeetingStatus | None = None,
    since: datetime | None = None,
) -> tuple[list[Meeting], int]:
    """Return a paginated meeting list."""

    filters = [Meeting.owner_id == account_id_for_session(session)]
    if status:
        filters.append(Meeting.status == status)
    if since:
        filters.append(Meeting.held_at >= since)
    query = select(Meeting).where(*filters).order_by(Meeting.held_at.desc())
    items = session.scalars(query.limit(limit).offset(offset)).all()
    total = session.scalar(select(func.count()).select_from(Meeting).where(*filters)) or 0
    return list(items), total
