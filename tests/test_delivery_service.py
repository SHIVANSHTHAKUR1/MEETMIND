"""Approval-gated email delivery tests."""

from datetime import UTC, datetime

import pytest

from meetmind.api.schemas.meetings import MeetingCreate
from meetmind.api.schemas.transcripts import TranscriptImport
from meetmind.domain.enums import DeliveryStatus
from meetmind.domain.extraction import ChunkExtraction
from meetmind.errors import ConflictError
from meetmind.processing.agent import CallableExtractor
from meetmind.services.analysis import analyze_meeting
from meetmind.services.delivery import send_approved_email
from meetmind.services.meetings import create_meeting, import_transcript
from meetmind.services.personalization import generate_email_drafts


class FakeEmailSender:
    """Deterministic sender test double."""

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    def send(
        self,
        *,
        recipient: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        """Record one outbound message without using a network."""

        self.messages.append(
            {
                "recipient": recipient,
                "subject": subject,
                "body_text": body_text,
                "body_html": body_html,
            }
        )


def _create_draft(session):
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Delivery",
            held_at="2026-10-01T10:00:00Z",
            source="import",
            participants=[{"name": "A", "email": "a@example.com", "attended": True}],
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[{"speaker": "A", "start": 0, "end": 1, "text": "Ready"}]
        ),
    )
    analyze_meeting(
        session,
        meeting.id,
        CallableExtractor(lambda _: ChunkExtraction(key_takeaways=["Ready."])),
        model_name="delivery-test",
    )
    return meeting, generate_email_drafts(session, meeting.id)[0]


def test_send_approved_email_uses_person_email_and_marks_sent(session) -> None:
    meeting, delivery = _create_draft(session)
    delivery.approved_at = datetime.now(UTC)
    sender = FakeEmailSender()

    sent = send_approved_email(session, meeting.id, delivery.id, sender)

    assert sent.status == DeliveryStatus.SENT
    assert sent.sent_at is not None
    assert sender.messages[0]["recipient"] == "a@example.com"


def test_send_email_rejects_unapproved_draft(session) -> None:
    meeting, delivery = _create_draft(session)

    with pytest.raises(ConflictError, match="approved"):
        send_approved_email(session, meeting.id, delivery.id, FakeEmailSender())


def test_send_email_is_idempotently_rejected_after_success(session) -> None:
    meeting, delivery = _create_draft(session)
    delivery.approved_at = datetime.now(UTC)
    sender = FakeEmailSender()
    send_approved_email(session, meeting.id, delivery.id, sender)

    with pytest.raises(ConflictError, match="already been sent"):
        send_approved_email(session, meeting.id, delivery.id, sender)

    assert len(sender.messages) == 1
