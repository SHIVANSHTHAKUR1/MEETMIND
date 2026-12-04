"""Email draft persistence tests."""

from datetime import UTC, datetime

from meetmind.api.schemas.meetings import MeetingCreate
from meetmind.api.schemas.transcripts import TranscriptImport
from meetmind.db.models import Delivery
from meetmind.domain.enums import DeliveryStatus
from meetmind.domain.extraction import ChunkExtraction
from meetmind.processing.agent import CallableExtractor
from meetmind.services.analysis import analyze_meeting
from meetmind.services.meetings import create_meeting, import_transcript
from meetmind.services.personalization import generate_email_drafts, list_email_drafts


def test_generate_drafts_replaces_drafts_and_preserves_sent_rows(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Draft persistence",
            held_at="2026-10-01T10:00:00Z",
            source="import",
            participants=[
                {"name": "A", "email": "a@example.com", "attended": True},
                {"name": "B", "email": "b@example.com", "attended": False},
            ],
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
        model_name="draft-test",
    )

    first = generate_email_drafts(session, meeting.id)
    first[0].status = DeliveryStatus.SENT
    first[0].subject = "Sent subject"
    session.flush()
    second = generate_email_drafts(session, meeting.id)
    rows = list_email_drafts(session, meeting.id)

    assert len(second) == 1
    assert len(rows) == 2
    sent = [row for row in rows if row.status == DeliveryStatus.SENT]
    drafts = [row for row in rows if row.status == DeliveryStatus.DRAFT]
    assert len(sent) == 1
    assert sent[0].subject == "Sent subject"
    assert len(drafts) == 1
    assert drafts[0].person_id != sent[0].person_id
    assert session.query(Delivery).count() == 2


def test_regeneration_preserves_approved_draft(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Approved draft",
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
        model_name="approval-test",
    )

    first = generate_email_drafts(session, meeting.id)
    first[0].subject = "Human reviewed"
    first[0].approved_at = datetime.now(UTC)
    session.flush()
    second = generate_email_drafts(session, meeting.id)

    assert second == []
    rows = list_email_drafts(session, meeting.id)
    assert len(rows) == 1
    assert rows[0].subject == "Human reviewed"
    assert rows[0].approved_at is not None
