"""Bounded multi-agent coordination for meeting intelligence extraction."""

import logging
from dataclasses import dataclass
from typing import Literal

from meetmind.domain.extraction import ChunkExtraction
from meetmind.processing.agent import ChunkExtractor
from meetmind.processing.segmentation import TranscriptChunk

logger = logging.getLogger(__name__)

AgentRole = Literal["summarizer", "decision_agent", "action_agent", "risk_agent"]


@dataclass(frozen=True)
class AgentPlan:
    """Plan selected for one transcript chunk."""

    roles: tuple[AgentRole, ...]
    rationale: str


@dataclass(frozen=True)
class AgentReview:
    """Critic result for one coordinated extraction."""

    confidence: float
    missing_roles: tuple[AgentRole, ...]


class MeetingAgentPlanner:
    """Select specialist agents from transcript signals."""

    def plan(self, chunk: TranscriptChunk) -> AgentPlan:
        """Choose bounded specialist roles for a transcript chunk."""

        text = " ".join(segment.text.casefold() for segment in chunk.segments)
        roles: list[AgentRole] = ["summarizer"]
        if any(word in text for word in ("decide", "agreed", "approve", "we will")):
            roles.append("decision_agent")
        if any(
            word in text
            for word in ("will ", "owner", " by ", "deadline", "follow up", "action")
        ):
            roles.append("action_agent")
        if any(word in text for word in ("risk", "blocked", "issue", "concern", "open")):
            roles.append("risk_agent")
        return AgentPlan(
            tuple(dict.fromkeys(roles)),
            "Transcript signals selected specialist passes.",
        )


class MeetingAgentCritic:
    """Review extraction coverage and request bounded specialist retries."""

    def review(self, plan: AgentPlan, extraction: ChunkExtraction) -> AgentReview:
        """Assess whether selected specialist roles produced evidence."""

        missing: list[AgentRole] = []
        if "decision_agent" in plan.roles and not extraction.decisions:
            missing.append("decision_agent")
        if "action_agent" in plan.roles and not extraction.action_items:
            missing.append("action_agent")
        if "risk_agent" in plan.roles and not extraction.unresolved_issues:
            missing.append("risk_agent")
        covered = len(plan.roles) - len(missing)
        confidence = round(covered / max(1, len(plan.roles)), 2)
        return AgentReview(confidence, tuple(missing))


class AgenticMeetingExtractor:
    """Coordinate planning, specialist extraction, and one critic retry."""

    def __init__(
        self,
        extractor: ChunkExtractor,
        *,
        planner: MeetingAgentPlanner | None = None,
        critic: MeetingAgentCritic | None = None,
    ) -> None:
        self._extractor = extractor
        self._planner = planner or MeetingAgentPlanner()
        self._critic = critic or MeetingAgentCritic()

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Run a bounded plan-execute-critic loop for one chunk."""

        plan = self._planner.plan(chunk)
        logger.info(
            "Extraction plan chunk=%d role_count=%d roles=%s",
            chunk.index,
            len(plan.roles),
            ",".join(plan.roles),
        )
        extraction = self._run_specialists(plan, chunk)
        review = self._critic.review(plan, extraction)
        if review.missing_roles and callable(
            getattr(self._extractor, "extract_role", None)
        ):
            logger.info(
                "Retrying missing extraction roles chunk=%d roles=%s",
                chunk.index,
                ",".join(review.missing_roles),
            )
            retry_plan = AgentPlan(review.missing_roles, plan.rationale)
            retry = self._run_specialists(retry_plan, chunk)
            extraction = _merge_specialist_results([extraction, retry])
        return extraction

    def _run_specialists(
        self, plan: AgentPlan, chunk: TranscriptChunk
    ) -> ChunkExtraction:
        """Run selected specialist prompts and merge their typed outputs."""

        results: list[ChunkExtraction] = []
        role_extractor = getattr(self._extractor, "extract_role", None)
        for role in plan.roles:
            if callable(role_extractor):
                results.append(role_extractor(chunk, role))
            else:
                results.append(self._extractor.extract(chunk))
                break
        return _merge_specialist_results(results)


def _merge_specialist_results(results: list[ChunkExtraction]) -> ChunkExtraction:
    """Combine specialist outputs while preserving each typed fact."""

    merged = ChunkExtraction()
    for result in results:
        merged.topics.extend(result.topics)
        merged.new_questions.extend(result.new_questions)
        merged.answers.extend(result.answers)
        merged.decisions.extend(result.decisions)
        merged.action_items.extend(result.action_items)
        merged.action_updates.extend(result.action_updates)
        merged.unresolved_issues.extend(result.unresolved_issues)
        merged.key_takeaways.extend(result.key_takeaways)
        merged.contributions.extend(result.contributions)
    return merged
