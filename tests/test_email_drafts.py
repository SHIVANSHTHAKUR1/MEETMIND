"""Deterministic email draft tests."""

from uuid import uuid4

from meetmind.personalization.context_pack import ContextPack
from meetmind.personalization.email_drafts import render_email_draft


def test_render_email_draft_personalizes_present_participant() -> None:
    pack = ContextPack(
        meeting_id=uuid4(),
        person_id=uuid4(),
        person_name="Present",
        person_email="present@example.com",
        attended=True,
        overview="The project is ready.",
        takeaways=["Ship the release."],
        assigned_actions=["Publish notes"],
        relevant_decisions=["Use the current plan."],
        contributions=["Clarified scope"],
    )

    draft = render_email_draft(pack, "Planning")

    assert draft.kind == "present"
    assert draft.subject == "Meeting follow-up: Planning"
    assert "Thank you for taking part in Planning." in draft.body_text
    assert "Key outcomes:" in draft.body_text
    assert "Your next steps:" in draft.body_text
    assert "Publish notes" in draft.body_text
    assert "Please reply if anything needs correction." in draft.body_text
    assert '<strong>Key outcomes</strong>' in draft.body_html
    assert '<strong>Your next steps</strong>' in draft.body_html
    assert '<table role="presentation"' in draft.body_html
    assert "background-color:#f4f7ff" in draft.body_html
    assert "Clarified scope" in draft.body_html


def test_render_email_draft_escapes_absent_participant_content() -> None:
    pack = ContextPack(
        meeting_id=uuid4(),
        person_id=uuid4(),
        person_name="Absent",
        person_email="absent@example.com",
        attended=False,
        overview="<unsafe>",
        takeaways=["Use <the> plan"],
    )

    draft = render_email_draft(pack, "Planning")

    assert draft.kind == "absent"
    assert draft.subject == "Meeting catch-up: Planning"
    assert "concise catch-up" in draft.body_text
    assert "&lt;unsafe&gt;" in draft.body_html
    assert "&lt;the&gt;" in draft.body_html


def test_email_draft_html_escapes_all_personalized_table_content() -> None:
    """Escape extracted meeting content in tables and the visible heading."""

    pack = ContextPack(
        meeting_id=uuid4(),
        person_id=uuid4(),
        person_name="Present",
        person_email="present@example.com",
        attended=True,
        overview=None,
        assigned_actions=["<script>alert(1)</script>"],
    )

    draft = render_email_draft(pack, "Planning <Review>")

    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in draft.body_html
    assert "Planning &lt;Review&gt;" in draft.body_html
    assert "<script>" not in draft.body_html
