"""Approval-gated outbound email delivery."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.db.models import Delivery, Person
from meetmind.delivery.sender import EmailSender
from meetmind.domain.enums import DeliveryStatus
from meetmind.errors import ConflictError, NotFoundError
from meetmind.services.meetings import get_meeting


def send_approved_email(
    session: Session,
    meeting_id: UUID,
    delivery_id: UUID,
    sender: EmailSender,
) -> Delivery:
    """Submit one approved draft to its provider and record provider acceptance."""

    meeting = get_meeting(session, meeting_id)
    delivery = session.scalar(
        select(Delivery).where(
            Delivery.id == delivery_id,
            Delivery.meeting_id == meeting_id,
        )
    )
    if delivery is None:
        raise NotFoundError("Email delivery not found.")
    if delivery.status == DeliveryStatus.SENT:
        raise ConflictError("Email has already been sent.")
    if delivery.approved_at is None:
        raise ConflictError("Email must be approved before sending.")

    person = session.scalar(
        select(Person).where(
            Person.id == delivery.person_id,
            Person.owner_id == meeting.owner_id,
        )
    )
    if person is None:
        raise NotFoundError("Email recipient not found.")
    sender.send(
        recipient=person.email,
        subject=delivery.subject,
        body_text=delivery.body_text,
        body_html=delivery.body_html,
    )
    delivery.status = DeliveryStatus.SENT
    delivery.sent_at = datetime.now(UTC)
    delivery.error = None
    session.flush()
    return delivery
