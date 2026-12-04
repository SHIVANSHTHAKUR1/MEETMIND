"""People directory API contracts."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PersonDirectoryItem(BaseModel):
    """One account-owned participant and its meeting history count."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    email: str
    meeting_count: int


class PeopleDirectoryResponse(BaseModel):
    """Paginated account-owned participant directory."""

    model_config = ConfigDict(extra="forbid")

    items: list[PersonDirectoryItem]
    total: int
