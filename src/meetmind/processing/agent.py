"""Provider-independent, resumable extraction graph."""

import logging
from collections.abc import Callable
from typing import Protocol, TypedDict, TypeVar, cast

from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from meetmind.domain.extraction import ChunkExtraction
from meetmind.domain.transcript import Transcript
from meetmind.processing.segmentation import TranscriptChunk, segment_transcript

logger = logging.getLogger(__name__)


class ChunkExtractor(Protocol):
    """Capability required by the extraction graph."""

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Extract structured facts from one transcript chunk."""


class ExtractionState(TypedDict, total=False):
    """Serializable state carried through the extraction graph."""

    transcript: Transcript
    chunks: list[TranscriptChunk]
    cursor: int
    extractions: list[ChunkExtraction]
    merged: ChunkExtraction
    checkpoint_cursor: int
    raw_extraction: ChunkExtraction
    validated_extraction: ChunkExtraction


def run_extraction(
    transcript: Transcript,
    extractor: ChunkExtractor,
    *,
    target_tokens: int = 2_000,
    start_cursor: int = 0,
    prior_extractions: list[ChunkExtraction] | None = None,
    checkpoint: Callable[[int, list[ChunkExtraction]], None] | None = None,
    persist: Callable[[list[ChunkExtraction]], None] | None = None,
) -> list[ChunkExtraction]:
    """Run extraction with validation, deterministic merging, and resume support."""

    chunks = segment_transcript(transcript.segments, target_tokens=target_tokens)
    logger.info(
        "Segmented transcript segments=%d chunks=%d target_estimated_tokens=%d "
        "resume_cursor=%d",
        len(transcript.segments),
        len(chunks),
        target_tokens,
        start_cursor,
    )
    if not 0 <= start_cursor <= len(chunks):
        raise ValueError("start_cursor must point to an available chunk")
    initial = list(prior_extractions or [])

    def load_context(_: ExtractionState) -> ExtractionState:
        return {
            "cursor": start_cursor,
            "extractions": initial,
            "chunks": chunks,
            "transcript": transcript,
            "merged": merge_extractions(initial),
            "checkpoint_cursor": start_cursor,
        }

    def extract(state: ExtractionState) -> ExtractionState:
        current = state["chunks"][state["cursor"]]
        return {**state, "raw_extraction": extractor.extract(current)}

    def validate_normalize(state: ExtractionState) -> ExtractionState:
        validated = ChunkExtraction.model_validate(state["raw_extraction"])
        return {**state, "validated_extraction": validated}

    def merge_state(state: ExtractionState) -> ExtractionState:
        extractions = [*state["extractions"], state["validated_extraction"]]
        return {**state, "extractions": extractions, "merged": merge_extractions(extractions)}

    def checkpoint_state(state: ExtractionState) -> ExtractionState:
        cursor = state["cursor"] + 1
        if checkpoint is not None:
            checkpoint(cursor, state["extractions"])
        return {**state, "cursor": cursor, "checkpoint_cursor": cursor}

    def finalize(state: ExtractionState) -> ExtractionState:
        return {**state, "merged": merge_extractions(state["extractions"])}

    def persist_state(state: ExtractionState) -> ExtractionState:
        if persist is not None:
            persist(state["extractions"])
        return state

    def route(state: ExtractionState) -> str:
        return "extract" if state["cursor"] < len(state["chunks"]) else "finalize"

    graph = StateGraph(ExtractionState)
    graph.add_node("load_context", RunnableLambda(load_context))
    graph.add_node("extract", RunnableLambda(extract))
    graph.add_node("validate_normalize", RunnableLambda(validate_normalize))
    graph.add_node("merge_state", RunnableLambda(merge_state))
    graph.add_node("checkpoint", RunnableLambda(checkpoint_state))
    graph.add_node("finalize", RunnableLambda(finalize))
    graph.add_node("persist", RunnableLambda(persist_state))
    graph.add_edge(START, "load_context")
    graph.add_conditional_edges(
        "load_context",
        route,
        {"extract": "extract", "finalize": "finalize"},
    )
    graph.add_edge("extract", "validate_normalize")
    graph.add_edge("validate_normalize", "merge_state")
    graph.add_edge("merge_state", "checkpoint")
    graph.add_conditional_edges("checkpoint", route, {"extract": "extract", "finalize": "finalize"})
    graph.add_edge("finalize", "persist")
    graph.add_edge("persist", END)
    result = graph.compile().invoke(
        {
            "transcript": transcript,
            "chunks": chunks,
            "cursor": start_cursor,
            "extractions": initial,
            "merged": merge_extractions(initial),
            "checkpoint_cursor": start_cursor,
        },
        config={"recursion_limit": max(25, len(chunks) * 6 + 10)},
    )
    return cast(list[ChunkExtraction], result["extractions"])


def merge_extractions(extractions: list[ChunkExtraction]) -> ChunkExtraction:
    """Merge chunk results and remove duplicate facts deterministically."""

    merged = ChunkExtraction()
    for extraction in extractions:
        merged.topics.extend(extraction.topics)
        merged.new_questions.extend(extraction.new_questions)
        merged.answers.extend(extraction.answers)
        merged.decisions.extend(extraction.decisions)
        merged.action_items.extend(extraction.action_items)
        merged.action_updates.extend(extraction.action_updates)
        merged.unresolved_issues.extend(extraction.unresolved_issues)
        merged.key_takeaways.extend(extraction.key_takeaways)
        merged.contributions.extend(extraction.contributions)
    merged.topics = _merge_unique(
        merged.topics, lambda item: item.name.casefold()
    )
    merged.new_questions = _merge_unique(
        merged.new_questions, lambda item: item.text.casefold()
    )
    merged.decisions = _merge_unique(merged.decisions, lambda item: item.text.casefold())
    merged.action_items = _merge_unique(
        merged.action_items, lambda item: item.task.casefold()
    )
    merged.unresolved_issues = _merge_unique(
        merged.unresolved_issues, lambda item: item.text.casefold()
    )
    merged.key_takeaways = list(dict.fromkeys(merged.key_takeaways))[:3]
    merged.contributions = _merge_unique(
        merged.contributions,
        lambda item: f"{item.person.casefold()}:{item.point.casefold()}",
    )[:3]
    return merged


ItemT = TypeVar("ItemT")


def _unique(items: list[ItemT], key: Callable[[ItemT], str]) -> list[ItemT]:
    """Keep the first item for each deterministic identity key."""

    seen: set[str] = set()
    result: list[ItemT] = []
    for item in items:
        identity = key(item)
        if identity not in seen:
            seen.add(identity)
            result.append(item)
    return result


def _merge_unique(items: list[ItemT], key: Callable[[ItemT], str]) -> list[ItemT]:
    """Deduplicate items while combining evidence from repeated mentions."""

    result: list[ItemT] = []
    positions: dict[str, int] = {}
    for item in items:
        identity = key(item)
        position = positions.get(identity)
        if position is None:
            positions[identity] = len(result)
            result.append(item)
            continue
        existing = result[position]
        if hasattr(existing, "evidence") and hasattr(item, "evidence"):
            evidence = sorted(set(existing.evidence).union(item.evidence))
            model = cast(BaseModel, existing)
            result[position] = cast(
                ItemT, model.model_copy(update={"evidence": evidence})
            )
    return result


class CallableExtractor:
    """Adapter for a deterministic function or a provider test double."""

    def __init__(self, function: Callable[[TranscriptChunk], ChunkExtraction]) -> None:
        self._function = function

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Extract one chunk through the configured callable."""

        return self._function(chunk)
