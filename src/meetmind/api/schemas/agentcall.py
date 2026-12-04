"""AgentCall live meeting contracts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentCallStart(BaseModel):
    """Start an AgentCall bot session for a meeting."""

    model_config = ConfigDict(extra="forbid")

    meet_url: str = Field(min_length=1, max_length=500)
    bot_name: str | None = Field(default=None, min_length=1, max_length=100)


class AgentCallMeetingStart(BaseModel):
    """Create an internal meeting and start AgentCall in one request."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    agenda: str | None = Field(default=None, max_length=5000)
    meet_url: str = Field(min_length=1, max_length=500)
    bot_name: str | None = Field(default=None, min_length=1, max_length=100)


class AgentCallEvent(BaseModel):
    """One transcript event received from an AgentCall connector."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["transcript", "participant", "ended"]
    speaker: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, min_length=3, max_length=320)
    start: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    end: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    text: str | None = Field(default=None, min_length=1, max_length=5000)


class AgentCallEventResponse(BaseModel):
    """Result of accepting an AgentCall event."""

    meeting_id: str
    accepted: bool
    event_type: str
    segment_index: int | None
    status: str


class AgentCallLeaveResponse(BaseModel):
    """Result of requesting that an AgentCall bot leave its meeting."""

    meeting_id: str
    status: Literal["ending", "ended"]
