"""Knowledge retrieval API contracts."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel

from meetmind.domain.enums import ActionStatus, QuestionStatus


class KnowledgeTopicResponse(BaseModel):
    """A persisted meeting topic."""

    id: UUID
    name: str
    summary: str | None


class KnowledgeQuestionResponse(BaseModel):
    """A persisted question and answer."""

    id: UUID
    asked_by: str | None
    question: str
    status: QuestionStatus
    answered_by: str | None
    answer: str | None
    evidence: list[int]


class KnowledgeDecisionResponse(BaseModel):
    """A persisted meeting decision."""

    id: UUID
    text: str
    topic: str | None
    affects: list[str]
    evidence: list[int]


class KnowledgeActionResponse(BaseModel):
    """A persisted action item."""

    id: UUID
    task: str
    assignee: str | None
    deadline_text: str | None
    deadline_date: date | None
    status: ActionStatus
    needs_review: bool
    evidence: list[int]


class KnowledgeIssueResponse(BaseModel):
    """A persisted unresolved issue."""

    id: UUID
    text: str
    evidence: list[int]


class ResponsibilityResponse(BaseModel):
    """Action-item identifiers grouped by assignee."""

    person: str
    action_item_ids: list[UUID]


class KnowledgeResponse(BaseModel):
    """All persisted knowledge for a meeting's latest analysis run."""

    meeting_id: UUID
    run_id: UUID
    overview: str | None
    topics: list[KnowledgeTopicResponse]
    questions: list[KnowledgeQuestionResponse]
    decisions: list[KnowledgeDecisionResponse]
    action_items: list[KnowledgeActionResponse]
    issues: list[KnowledgeIssueResponse]
    takeaways: list[str]
    responsibilities: list[ResponsibilityResponse]
