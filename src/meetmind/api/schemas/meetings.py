"""Meeting and participant API contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from meetmind.domain.enums import MeetingSource, MeetingStatus


class ParticipantCreate(BaseModel):
    """Participant supplied when creating a meeting."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    attended: bool = False


class MeetingCreate(BaseModel):
    """Create-meeting request."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    agenda: str | None = Field(default=None, max_length=5000)
    held_at: datetime
    source: MeetingSource
    participants: list[ParticipantCreate] = Field(default_factory=list)


class ParticipantResponse(BaseModel):
    """Participant response."""

    id: UUID
    name: str
    email: str
    attended: bool


class MeetingResponse(BaseModel):
    """Meeting response."""

    id: UUID
    title: str
    agenda: str | None
    held_at: datetime
    source: MeetingSource
    status: MeetingStatus
    language: str
    agentcall_joined_at: datetime | None = None
    duration_sec: int | None = None
    agentcall_active: bool = False
    participants: list[ParticipantResponse] = Field(default_factory=list)


class MeetingListResponse(BaseModel):
    """Paginated meeting response."""

    items: list[MeetingResponse]
    total: int


class AttendanceEntry(BaseModel):
    """Attendance update for one participant."""

    email: EmailStr
    attended: bool


class AttendanceUpdate(BaseModel):
    """Attendance update request."""

    attendance: list[AttendanceEntry] = Field(min_length=1)


class SpeakerMapUpdate(BaseModel):
    """Speaker-label to participant-email mapping."""

    map: dict[str, EmailStr] = Field(min_length=1)


class ParticipantAttendanceResponse(BaseModel):
    """Attendance response row."""

    email: str
    attended: bool
    speaker_label: str | None
