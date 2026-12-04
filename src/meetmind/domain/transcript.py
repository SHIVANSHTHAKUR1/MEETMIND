"""Validated transcript domain models."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TranscriptSegment(BaseModel):
    """One speaker-labelled segment in a transcript."""

    model_config = ConfigDict(extra="forbid")

    idx: int = Field(ge=0)
    speaker: str = Field(min_length=1, max_length=100)
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(min_length=1, max_length=5000)

    @model_validator(mode="after")
    def validate_timing(self) -> "TranscriptSegment":
        """Ensure a segment does not end before it starts."""

        if self.start > self.end:
            raise ValueError("segment start must be less than or equal to end")
        return self


class Transcript(BaseModel):
    """An ordered, non-empty transcript."""

    model_config = ConfigDict(extra="forbid")

    segments: list[TranscriptSegment] = Field(min_length=1, max_length=20_000)

    @model_validator(mode="after")
    def validate_order(self) -> "Transcript":
        """Ensure segment indexes and timestamps are ordered."""

        indexes = [segment.idx for segment in self.segments]
        if indexes != list(range(len(indexes))):
            raise ValueError("segment indexes must be contiguous and start at zero")
        if any(
            left.start > right.start
            for left, right in zip(self.segments, self.segments[1:], strict=False)
        ):
            raise ValueError("segments must be ordered by start time")
        return self
