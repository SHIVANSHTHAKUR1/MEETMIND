from meetmind.domain.extraction import (
    ChunkExtraction,
    ExtractedAction,
    ExtractedDecision,
)
from meetmind.domain.transcript import TranscriptSegment
from meetmind.processing.agentic import AgenticMeetingExtractor, MeetingAgentPlanner
from meetmind.processing.segmentation import TranscriptChunk


class FakeExtractor:
    def __init__(self) -> None:
        self.calls = 0

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        self.calls += 1
        return ChunkExtraction(
            action_items=[
                ExtractedAction(task="Complete testing", assignee="Jordan", evidence=[0])
            ]
        )


class RoleExtractor(FakeExtractor):
    def __init__(self) -> None:
        super().__init__()
        self.roles: list[str] = []

    def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
        self.roles.append(role)
        if role == "decision_agent":
            if self.roles.count(role) == 1:
                return ChunkExtraction()
            return ChunkExtraction(
                decisions=[
                    ExtractedDecision(
                        text="Testing was approved",
                        evidence=[0],
                    )
                ]
            )
        if role == "action_agent":
            return self.extract(chunk)
        return ChunkExtraction()


def test_planner_selects_specialists_from_transcript_signals() -> None:
    chunk = TranscriptChunk(
        index=0,
        segments=[
            TranscriptSegment(
                idx=0,
                speaker="Alex",
                start=0,
                end=3,
                text="We agreed Jordan will complete testing by Friday and risks remain.",
            )
        ],
        context=[],
    )

    plan = MeetingAgentPlanner().plan(chunk)

    assert plan.roles == ("summarizer", "decision_agent", "action_agent", "risk_agent")


def test_agentic_extractor_runs_one_bounded_critic_retry() -> None:
    provider = FakeExtractor()
    chunk = TranscriptChunk(
        index=0,
        segments=[
            TranscriptSegment(
                idx=0,
                speaker="Jordan",
                start=0,
                end=3,
                text="Jordan will complete testing by Friday.",
            )
        ],
        context=[],
    )

    result = AgenticMeetingExtractor(provider).extract(chunk)

    assert result.action_items[0].task == "Complete testing"
    assert provider.calls == 1


def test_agentic_extractor_delegates_selected_roles() -> None:
    provider = RoleExtractor()
    chunk = TranscriptChunk(
        index=0,
        segments=[
            TranscriptSegment(
                idx=0,
                speaker="Alex",
                start=0,
                end=3,
                text="We agreed Jordan will complete testing by Friday.",
            )
        ],
        context=[],
    )

    result = AgenticMeetingExtractor(provider).extract(chunk)

    assert provider.roles == [
        "summarizer",
        "decision_agent",
        "action_agent",
        "decision_agent",
    ]
    assert len(result.decisions) == 1
    assert len(result.action_items) == 1
