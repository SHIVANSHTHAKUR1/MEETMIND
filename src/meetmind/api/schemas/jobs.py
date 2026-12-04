"""Job API contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from meetmind.domain.enums import JobStatus, JobType


class JobResponse(BaseModel):
    """Job status response."""

    model_config = {"from_attributes": True}

    id: UUID
    type: JobType
    status: JobStatus
    progress: int
    error: str | None
    meeting_id: UUID | None
    created_at: datetime
    finished_at: datetime | None
