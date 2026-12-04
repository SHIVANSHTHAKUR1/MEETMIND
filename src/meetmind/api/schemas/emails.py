"""Email draft API contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from meetmind.domain.enums import DeliveryStatus


class EmailDraftResponse(BaseModel):
    """A reviewable participant email draft."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    meeting_id: UUID
    person_id: UUID
    kind: str
    subject: str
    body_text: str
    body_html: str
    status: DeliveryStatus
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None


class EmailDraftUpdate(BaseModel):
    """Human edits and approval for one email draft."""

    subject: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    approved: bool | None = None
