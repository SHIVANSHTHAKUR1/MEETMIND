"""Personalization and email draft persistence service."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from meetmind.db.models import Delivery
from meetmind.domain.enums import DeliveryStatus
from meetmind.errors import ConflictError, NotFoundError
from meetmind.personalization.context_pack import build_context_packs
from meetmind.personalization.email_drafts import EmailDraft, render_email_draft
from meetmind.services.meetings import get_meeting


def generate_email_drafts(session: Session, meeting_id: UUID) -> list[Delivery]:
    """Generate and persist drafts while preserving sent deliveries."""

    meeting = get_meeting(session, meeting_id)
    packs = build_context_packs(session, meeting_id)
    sent_person_ids = set(
        session.scalars(
            select(Delivery.person_id).where(
                Delivery.meeting_id == meeting_id,
                Delivery.status == DeliveryStatus.SENT,
            )
        )
    )
    approved_person_ids = set(
        session.scalars(
            select(Delivery.person_id).where(
                Delivery.meeting_id == meeting_id,
                Delivery.approved_at.is_not(None),
            )
        )
    )
    session.execute(
        delete(Delivery).where(
            Delivery.meeting_id == meeting_id,
            Delivery.status == DeliveryStatus.DRAFT,
            Delivery.approved_at.is_(None),
        )
    )
    drafts: list[Delivery] = []
    for pack in packs:
        if pack.person_id in sent_person_ids or pack.person_id in approved_person_ids:
            continue
        draft: EmailDraft = render_email_draft(pack, meeting.title)
        row = Delivery(
            meeting_id=meeting_id,
            person_id=pack.person_id,
            kind=draft.kind,
            subject=draft.subject,
            body_text=draft.body_text,
            body_html=draft.body_html,
            status=DeliveryStatus.DRAFT,
        )
        session.add(row)
        drafts.append(row)
    session.flush()
    return drafts


def list_email_drafts(session: Session, meeting_id: UUID) -> list[Delivery]:
    """List all persisted deliveries for a meeting in recipient order."""

    get_meeting(session, meeting_id)
    return list(session.scalars(
        select(Delivery)
        .where(Delivery.meeting_id == meeting_id)
        .order_by(Delivery.created_at)
    ).all())


def update_email_draft(
    session: Session,
    meeting_id: UUID,
    delivery_id: UUID,
    *,
    subject: str | None = None,
    body_text: str | None = None,
    body_html: str | None = None,
    approved: bool | None = None,
) -> Delivery:
    """Edit or approve one unsent draft."""

    get_meeting(session, meeting_id)
    delivery = session.scalar(
        select(Delivery).where(
            Delivery.id == delivery_id,
            Delivery.meeting_id == meeting_id,
        )
    )
    if delivery is None:
        raise NotFoundError("Email draft not found.")
    if delivery.status == DeliveryStatus.SENT:
        raise ConflictError("Sent email drafts cannot be modified.")
    if subject is not None:
        delivery.subject = subject
    if body_text is not None:
        delivery.body_text = body_text
    if body_html is not None:
        delivery.body_html = body_html
    if approved is True:
        delivery.approved_at = datetime.now(UTC)
    elif approved is False:
        delivery.approved_at = None
    session.flush()
    return delivery
