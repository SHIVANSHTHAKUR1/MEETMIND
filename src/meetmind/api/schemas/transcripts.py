"""Transcript API contracts."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class TranscriptSegmentInput(BaseModel):
    """Imported transcript segment."""

    model_config = ConfigDict(extra="forbid")

    speaker: str = Field(min_length=1, max_length=100)
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(ge=0, allow_inf_nan=False)
    text: str = Field(min_length=1, max_length=5000)


class TranscriptImport(BaseModel):
    """Transcript import request."""

    model_config = ConfigDict(extra="forbid")

    segments: list[TranscriptSegmentInput] = Field(min_length=1, max_length=20_000)


class TranscriptSegmentUpdate(BaseModel):
    """Edited text for one persisted transcript segment."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[
        str, StringConstraints(min_length=1, max_length=5000, strip_whitespace=True)
    ]


class TranscriptSegmentResponse(BaseModel):
    """Transcript segment response."""

    id: UUID
    idx: int
    speaker: str
    start: float
    end: float
    text: str
    person_id: UUID | None


class TranscriptResponse(BaseModel):
    """Paginated transcript response."""

    items: list[TranscriptSegmentResponse]
    total: int


class TranscriptImportResponse(BaseModel):
    """Transcript import result."""

    segment_count: int
