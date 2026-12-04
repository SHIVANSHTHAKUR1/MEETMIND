"""Build deterministic participant context packs from persisted meeting knowledge."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.db.models import (
    ActionItem,
    Contribution,
    Decision,
    DecisionParticipant,
    MeetingParticipant,
    Person,
)
from meetmind.domain.enums import ActionStatus
from meetmind.errors import ConflictError
from meetmind.services.meetings import get_meeting


class ContextPack(BaseModel):
    """Personalized, provider-independent context for one participant."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: UUID
    person_id: UUID
    person_name: str
    person_email: str
    attended: bool
    overview: str | None
    takeaways: list[str] = Field(default_factory=list)
    assigned_actions: list[str] = Field(default_factory=list)
    relevant_decisions: list[str] = Field(default_factory=list)
    contributions: list[str] = Field(default_factory=list)


def build_context_packs(session: Session, meeting_id: UUID) -> list[ContextPack]:
    """Build deterministic context packs for every meeting participant."""

    meeting = get_meeting(session, meeting_id)
    if meeting.latest_run_id is None:
        raise ConflictError("Meeting has not been analyzed.")

    participants = session.execute(
        select(MeetingParticipant, Person)
        .join(Person, Person.id == MeetingParticipant.person_id)
        .where(
            MeetingParticipant.meeting_id == meeting_id,
            Person.owner_id == meeting.owner_id,
        )
        .order_by(Person.name, Person.id)
    ).all()
    actions = session.scalars(
        select(ActionItem)
        .where(
            ActionItem.meeting_id == meeting_id,
            ActionItem.run_id == meeting.latest_run_id,
            ActionItem.status == ActionStatus.PENDING,
        )
        .order_by(ActionItem.created_at)
    ).all()
    decisions = session.scalars(
        select(Decision)
        .where(
            Decision.meeting_id == meeting_id,
            Decision.run_id == meeting.latest_run_id,
        )
        .order_by(Decision.created_at)
    ).all()
    contributions = session.scalars(
        select(Contribution)
        .where(
            Contribution.meeting_id == meeting_id,
            Contribution.run_id == meeting.latest_run_id,
        )
        .order_by(Contribution.created_at)
    ).all()

    affected_by_decision = {
        decision_id: set(
            session.scalars(
                select(DecisionParticipant.person_id).where(
                    DecisionParticipant.decision_id == decision_id
                )
            )
        )
        for decision_id in (decision.id for decision in decisions)
    }
    packs: list[ContextPack] = []
    for participant, person in participants:
        assigned = [
            action.task
            for action in actions
            if action.assignee_id == person.id
            or (
                action.assignee_id is None
                and action.assignee_raw is not None
                and action.assignee_raw.casefold() == person.name.casefold()
            )
        ]
        relevant_decisions = [
            decision.text
            for decision in decisions
            if person.id in affected_by_decision[decision.id]
        ]
        own_contributions = [
            contribution.point
            for contribution in contributions
            if contribution.person_id == person.id
        ]
        packs.append(
            ContextPack(
                meeting_id=meeting_id,
                person_id=person.id,
                person_name=person.name,
                person_email=person.email,
                attended=participant.attended,
                overview=meeting.overview,
                takeaways=list(meeting.takeaways),
                assigned_actions=assigned,
                relevant_decisions=relevant_decisions,
                contributions=own_contributions,
            )
        )
    return packs
