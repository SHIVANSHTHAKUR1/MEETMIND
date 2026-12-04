"""Sample transcript extraction graph tests."""

import json
from pathlib import Path

import pytest

from meetmind.domain.extraction import (
    ChunkExtraction,
    ExtractedAction,
    ExtractedDecision,
    NewQuestion,
)
from meetmind.domain.transcript import Transcript
from meetmind.processing.agent import CallableExtractor, merge_extractions, run_extraction
from meetmind.processing.segmentation import TranscriptChunk, segment_transcript


def test_sample_transcript_runs_through_langgraph() -> None:
    fixture = Path(__file__).parent / "fixtures" / "sample_transcript.json"
    transcript = Transcript.model_validate(json.loads(fixture.read_text(encoding="utf-8")))

    def extract(chunk: TranscriptChunk) -> ChunkExtraction:
        text = " ".join(segment.text for segment in chunk.segments)
        if "Should we use PostgreSQL" in text:
            return ChunkExtraction(
                new_questions=[
                    NewQuestion(
                        asker="Jordan",
                        text="Should we use PostgreSQL for the production database?",
                        evidence=[1],
                    )
                ]
            )
        return ChunkExtraction(
            decisions=[
                ExtractedDecision(
                    text="Use PostgreSQL for the production database.",
                    topic="Database",
                    affected=["Jordan"],
                    evidence=[2],
                )
            ],
            action_items=[
                ExtractedAction(
                    task="Configure PostgreSQL",
                    assignee="Jordan",
                    deadline_text="by Friday",
                    evidence=[2],
                )
            ],
        )

    extractions = run_extraction(
        transcript,
        CallableExtractor(extract),
        target_tokens=40,
    )

    assert len(extractions) == 2
    assert extractions[0].new_questions[0].asker == "Jordan"
    assert extractions[1].action_items[0].deadline_text == "by Friday"


def test_extraction_resumes_from_checkpoint_and_deduplicates() -> None:
    transcript = Transcript(
        segments=[
            {"idx": 0, "speaker": "A", "start": 0, "end": 1, "text": "Database"},
            {"idx": 1, "speaker": "B", "start": 1, "end": 2, "text": "Database"},
        ]
    )
    checkpoints: list[int] = []
    calls = 0

    def extract(_: TranscriptChunk) -> ChunkExtraction:
        nonlocal calls
        calls += 1
        return ChunkExtraction(key_takeaways=["Use PostgreSQL"])

    first = run_extraction(
        transcript,
        CallableExtractor(extract),
        target_tokens=1,
        checkpoint=lambda cursor, _: checkpoints.append(cursor),
    )
    resumed = run_extraction(
        transcript,
        CallableExtractor(extract),
        target_tokens=1,
        start_cursor=1,
        prior_extractions=first[:1],
    )

    assert checkpoints == [1, 2]
    assert calls == 3
    assert len(resumed) == 2
    assert resumed[0].key_takeaways == ["Use PostgreSQL"]


def test_long_transcript_chunks_and_resumes_without_duplicates() -> None:
    """Process a realistic multi-speaker transcript in bounded resumable chunks."""

    speakers = ["Asha", "Ben", "Chen", "Divya", "Eli", "Fatima"]
    transcript = Transcript(
        segments=[
            {
                "idx": index,
                "speaker": speakers[index % len(speakers)],
                "start": index * 2.5,
                "end": index * 2.5 + 2.0,
                "text": (
                    f"Turn {index}: the team reviewed the migration plan, "
                    "risks, ownership, and next steps."
                ),
            }
            for index in range(1_000)
        ]
    )
    chunks = segment_transcript(transcript.segments, target_tokens=80)
    assert len(chunks) > 50
    assert sum(len(chunk.segments) for chunk in chunks) == 1_000
    assert [segment.idx for chunk in chunks for segment in chunk.segments] == list(
        range(1_000)
    )
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current.context == previous.segments[-2:]

    first_calls: list[int] = []
    checkpoints: list[tuple[int, int]] = []
    failure_cursor = 17

    def failing_extract(chunk: TranscriptChunk) -> ChunkExtraction:
        first_calls.append(chunk.index)
        if chunk.index == failure_cursor:
            raise RuntimeError("simulated worker interruption")
        return ChunkExtraction(
            key_takeaways=["Review the migration plan."],
            contributions=[
                {
                    "person": chunk.segments[0].speaker,
                    "point": f"Turn {chunk.segments[0].idx}",
                    "evidence": [chunk.segments[0].idx],
                }
            ],
        )

    with pytest.raises(RuntimeError, match="simulated worker interruption"):
        run_extraction(
            transcript,
            CallableExtractor(failing_extract),
            target_tokens=80,
            checkpoint=lambda cursor, extractions: checkpoints.append(
                (cursor, len(extractions))
            ),
        )

    assert first_calls == list(range(failure_cursor + 1))
    assert checkpoints[-1] == (failure_cursor, failure_cursor)

    resumed_calls: list[int] = []

    def resumed_extract(chunk: TranscriptChunk) -> ChunkExtraction:
        resumed_calls.append(chunk.index)
        return ChunkExtraction(
            key_takeaways=["Review the migration plan."],
            contributions=[
                {
                    "person": chunk.segments[0].speaker,
                    "point": f"Turn {chunk.segments[0].idx}",
                    "evidence": [chunk.segments[0].idx],
                }
            ],
        )

    prior = [
        ChunkExtraction(
            key_takeaways=["Review the migration plan."],
            contributions=[
                {
                    "person": speakers[index % len(speakers)],
                    "point": f"Turn {index}",
                    "evidence": [index],
                }
            ],
        )
        for index in range(failure_cursor)
    ]
    completed = run_extraction(
        transcript,
        CallableExtractor(resumed_extract),
        target_tokens=80,
        start_cursor=failure_cursor,
        prior_extractions=prior,
    )
    assert resumed_calls == list(range(failure_cursor, len(chunks)))
    assert len(completed) == len(chunks)

    merged = merge_extractions(completed)
    assert merged.key_takeaways == ["Review the migration plan."]
    assert len(merged.contributions) == 3
    evidence = {
        item.point: item.evidence
        for item in merged.contributions
    }
    assert all(len(values) == 1 for values in evidence.values())
