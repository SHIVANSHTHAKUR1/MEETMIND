"""Read-only meeting knowledge queries."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.api.schemas.knowledge import (
    KnowledgeActionResponse,
    KnowledgeDecisionResponse,
    KnowledgeIssueResponse,
    KnowledgeQuestionResponse,
    KnowledgeResponse,
    KnowledgeTopicResponse,
    ResponsibilityResponse,
)
from meetmind.db.models import (
    ActionItem,
    AnalysisRun,
    Decision,
    DecisionParticipant,
    Issue,
    Person,
    Question,
    Topic,
)
from meetmind.errors import ConflictError
from meetmind.services.meetings import get_meeting


def get_knowledge(session: Session, meeting_id: UUID) -> KnowledgeResponse:
    """Return the latest persisted knowledge for a meeting."""

    meeting = get_meeting(session, meeting_id)
    if meeting.latest_run_id is None:
        raise ConflictError("Meeting has not been analyzed.")

    run = session.get(AnalysisRun, meeting.latest_run_id)
    if run is None:
        raise ConflictError("Latest analysis run is unavailable.")

    topics = session.scalars(
        select(Topic).where(Topic.meeting_id == meeting_id, Topic.run_id == run.id)
        .order_by(Topic.order, Topic.created_at)
    ).all()
    questions = session.scalars(
        select(Question).where(Question.meeting_id == meeting_id, Question.run_id == run.id)
        .order_by(Question.created_at)
    ).all()
    decisions = session.scalars(
        select(Decision).where(Decision.meeting_id == meeting_id, Decision.run_id == run.id)
        .order_by(Decision.created_at)
    ).all()
    actions = session.scalars(
        select(ActionItem).where(ActionItem.meeting_id == meeting_id, ActionItem.run_id == run.id)
        .order_by(ActionItem.created_at)
    ).all()
    issues = session.scalars(
        select(Issue).where(Issue.meeting_id == meeting_id, Issue.run_id == run.id)
        .order_by(Issue.created_at)
    ).all()

    people = {
        person.id: person
        for person in session.scalars(
            select(Person).where(Person.owner_id == meeting.owner_id)
        )
    }
    topic_names = {topic.id: topic.name for topic in topics}
    affected = {
        decision.id: [
            people[person_id].name
            for person_id in session.scalars(
                select(DecisionParticipant.person_id).where(
                    DecisionParticipant.decision_id == decision.id
                )
            )
            if person_id in people
        ]
        for decision in decisions
    }

    action_responsibilities: dict[str, list[UUID]] = {}
    action_responses: list[KnowledgeActionResponse] = []
    for action in actions:
        assignee = (
            people[action.assignee_id].name
            if action.assignee_id is not None and action.assignee_id in people
            else action.assignee_raw
        )
        label = assignee or "Unassigned"
        action_responsibilities.setdefault(label, []).append(action.id)
        action_responses.append(
            KnowledgeActionResponse(
                id=action.id,
                task=action.task,
                assignee=assignee,
                deadline_text=action.deadline_text,
                deadline_date=action.deadline_date,
                status=action.status,
                needs_review=action.needs_review,
                evidence=action.evidence,
            )
        )

    return KnowledgeResponse(
        meeting_id=meeting_id,
        run_id=run.id,
        overview=meeting.overview,
        topics=[
            KnowledgeTopicResponse(id=topic.id, name=topic.name, summary=topic.summary)
            for topic in topics
        ],
        questions=[
            KnowledgeQuestionResponse(
                id=question.id,
                asked_by=(
                    people[question.asked_by_id].name
                    if question.asked_by_id is not None and question.asked_by_id in people
                    else question.asked_by_raw
                ),
                question=question.question,
                status=question.status,
                answered_by=(
                    people[question.answered_by_id].name
                    if question.answered_by_id is not None and question.answered_by_id in people
                    else question.answered_by_raw
                ),
                answer=question.answer,
                evidence=question.evidence,
            )
            for question in questions
        ],
        decisions=[
            KnowledgeDecisionResponse(
                id=decision.id,
                text=decision.text,
                topic=(
                    topic_names.get(decision.topic_id)
                    if decision.topic_id is not None
                    else None
                ),
                affects=affected[decision.id],
                evidence=decision.evidence,
            )
            for decision in decisions
        ],
        action_items=action_responses,
        issues=[
            KnowledgeIssueResponse(id=issue.id, text=issue.text, evidence=issue.evidence)
            for issue in issues
        ],
        takeaways=meeting.takeaways,
        responsibilities=[
            ResponsibilityResponse(person=person, action_item_ids=ids)
            for person, ids in action_responsibilities.items()
        ],
    )
