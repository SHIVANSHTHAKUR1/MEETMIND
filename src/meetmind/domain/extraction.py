"""Structured extraction output accepted from an agent provider."""

from typing import Literal

from pydantic import BaseModel, Field


class TopicMention(BaseModel):
    """A topic mentioned in a transcript chunk."""

    name: str = Field(min_length=1, max_length=200)
    is_new: bool = True
    evidence: list[int] = Field(default_factory=list)


class NewQuestion(BaseModel):
    """A newly asked question."""

    asker: str | None = None
    text: str = Field(min_length=1)
    evidence: list[int] = Field(default_factory=list)


class AnswerLink(BaseModel):
    """An answer linked to an existing question reference."""

    question_ref: str
    answerer: str | None = None
    answer: str = Field(min_length=1)
    evidence: list[int] = Field(default_factory=list)


class ExtractedDecision(BaseModel):
    """A meeting decision."""

    text: str = Field(min_length=1)
    topic: str | None = None
    affected: list[str] = Field(default_factory=list)
    evidence: list[int] = Field(default_factory=list)


class ExtractedAction(BaseModel):
    """An action item with verbatim deadline text."""

    task: str = Field(min_length=1)
    assignee: str | None = None
    deadline_text: str | None = None
    evidence: list[int] = Field(default_factory=list)


class ActionUpdate(BaseModel):
    """An update to a previously extracted action."""

    action_ref: str
    assignee: str | None = None
    deadline_text: str | None = None
    status: Literal["pending", "done", "cancelled"] | None = None
    evidence: list[int] = Field(default_factory=list)


class ExtractedIssue(BaseModel):
    """An unresolved issue."""

    text: str = Field(min_length=1)
    evidence: list[int] = Field(default_factory=list)


class Contribution(BaseModel):
    """A concise participant contribution."""

    person: str
    point: str = Field(min_length=1, max_length=300)
    evidence: list[int] = Field(default_factory=list)


class ChunkExtraction(BaseModel):
    """The only structured payload accepted from a chunk extractor."""

    topics: list[TopicMention] = Field(default_factory=list)
    new_questions: list[NewQuestion] = Field(default_factory=list)
    answers: list[AnswerLink] = Field(default_factory=list)
    decisions: list[ExtractedDecision] = Field(default_factory=list)
    action_items: list[ExtractedAction] = Field(default_factory=list)
    action_updates: list[ActionUpdate] = Field(default_factory=list)
    unresolved_issues: list[ExtractedIssue] = Field(default_factory=list)
    key_takeaways: list[str] = Field(default_factory=list, max_length=3)
    contributions: list[Contribution] = Field(default_factory=list, max_length=3)
