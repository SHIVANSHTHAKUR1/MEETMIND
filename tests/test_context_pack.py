"""Participant context-pack tests."""

from meetmind.api.schemas.meetings import MeetingCreate
from meetmind.api.schemas.transcripts import TranscriptImport
from meetmind.domain.extraction import (
    ChunkExtraction,
    Contribution,
    ExtractedAction,
    ExtractedDecision,
)
from meetmind.personalization.context_pack import build_context_packs
from meetmind.processing.agent import CallableExtractor
from meetmind.services.analysis import analyze_meeting
from meetmind.services.meetings import create_meeting, import_transcript


def test_context_packs_separate_present_and_absent_participants(session) -> None:
    meeting = create_meeting(
        session,
        MeetingCreate(
            title="Personalization",
            held_at="2026-10-01T10:00:00Z",
            source="import",
            participants=[
                {"name": "Present", "email": "present@example.com", "attended": True},
                {"name": "Absent", "email": "absent@example.com", "attended": False},
            ],
        ),
    )
    import_transcript(
        session,
        meeting.id,
        TranscriptImport(
            segments=[{"speaker": "Present", "start": 0, "end": 1, "text": "Discussed work"}]
        ),
    )
    analyze_meeting(
        session,
        meeting.id,
        CallableExtractor(
            lambda _: ChunkExtraction(
                key_takeaways=["Work is ready."],
                decisions=[
                    ExtractedDecision(
                        text="Use the current plan.",
                        affected=["Present"],
                    )
                ],
                action_items=[ExtractedAction(task="Publish notes", assignee="Present")],
                contributions=[Contribution(person="Present", point="Clarified scope")],
            )
        ),
        model_name="context-pack-test",
    )

    packs = build_context_packs(session, meeting.id)

    assert [pack.person_name for pack in packs] == ["Absent", "Present"]
    absent, present = packs
    assert not absent.attended
    assert absent.assigned_actions == []
    assert present.attended
    assert present.assigned_actions == ["Publish notes"]
    assert present.relevant_decisions == ["Use the current plan."]
    assert present.contributions == ["Clarified scope"]
    assert present.takeaways == ["Work is ready."]
