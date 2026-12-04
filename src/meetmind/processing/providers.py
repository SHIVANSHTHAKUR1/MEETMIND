"""Gemini and Grok extraction providers with deterministic rotation."""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from meetmind.config import Settings
from meetmind.domain.extraction import ChunkExtraction
from meetmind.processing.segmentation import TranscriptChunk

logger = logging.getLogger(__name__)

HttpPost = Callable[[str, dict[str, str], bytes], bytes]


class ProviderError(RuntimeError):
    """Raised when a provider cannot return valid structured extraction."""


class InvalidProviderOutputError(ProviderError):
    """Raised when a provider response cannot be parsed as structured extraction."""


_MAX_PROVIDER_SPLIT_DEPTH = 2
_MAX_HTTP_ATTEMPTS = 2
_RETRYABLE_HTTP_STATUSES = {408, 429, 500, 502, 503, 504}
_PROVIDER_USER_AGENT = "MeetMind/0.1.0"


def _post_json(url: str, headers: dict[str, str], payload: bytes) -> bytes:
    request_headers = dict(headers)
    if not any(name.lower() == "user-agent" for name in request_headers):
        request_headers["User-Agent"] = _PROVIDER_USER_AGENT
    request = Request(url, data=payload, headers=request_headers, method="POST")
    endpoint = url.split("?")[0]
    request_bytes = len(payload)
    estimated_tokens = max(1, (request_bytes + 3) // 4)
    for attempt in range(1, _MAX_HTTP_ATTEMPTS + 1):
        started = time.perf_counter()
        try:
            with urlopen(request, timeout=60) as response:
                body = cast(bytes, response.read())
            logger.info(
                "Provider request completed endpoint=%s attempt=%d request_bytes=%d "
                "approx_request_tokens=%d latency_ms=%d",
                endpoint,
                attempt,
                request_bytes,
                estimated_tokens,
                round((time.perf_counter() - started) * 1000),
            )
            return body
        except HTTPError as exc:
            exc.read(4096)
            if exc.code in _RETRYABLE_HTTP_STATUSES and attempt < _MAX_HTTP_ATTEMPTS:
                logger.warning(
                    "Provider HTTP %s from %s; retrying transient failure "
                    "(attempt=%d request_bytes=%d approx_request_tokens=%d latency_ms=%d).",
                    exc.code,
                    endpoint,
                    attempt,
                    request_bytes,
                    estimated_tokens,
                    round((time.perf_counter() - started) * 1000),
                )
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                time.sleep(_retry_delay(attempt, retry_after))
                continue
            logger.error(
                "Provider HTTP %s from %s "
                "(attempt=%d request_bytes=%d approx_request_tokens=%d latency_ms=%d)",
                exc.code,
                endpoint,
                attempt,
                request_bytes,
                estimated_tokens,
                round((time.perf_counter() - started) * 1000),
            )
            msg = f"Provider request failed: {endpoint} (HTTP {exc.code})"
            raise ProviderError(msg) from exc
        except (TimeoutError, ConnectionError, URLError) as exc:
            if _is_temporary_network_error(exc) and attempt < _MAX_HTTP_ATTEMPTS:
                logger.warning(
                    "Provider network timeout for %s; retrying transient failure "
                    "(attempt=%d request_bytes=%d approx_request_tokens=%d latency_ms=%d).",
                    endpoint,
                    attempt,
                    request_bytes,
                    estimated_tokens,
                    round((time.perf_counter() - started) * 1000),
                )
                time.sleep(_retry_delay(attempt, None))
                continue
            logger.error(
                "Provider network error for %s "
                "(attempt=%d request_bytes=%d approx_request_tokens=%d latency_ms=%d): %s",
                endpoint,
                attempt,
                request_bytes,
                estimated_tokens,
                round((time.perf_counter() - started) * 1000),
                exc,
            )
            raise ProviderError(f"Provider request failed: {endpoint}") from exc
        except Exception as exc:
            logger.error(
                "Provider network error for %s "
                "(attempt=%d request_bytes=%d approx_request_tokens=%d latency_ms=%d): %s",
                endpoint,
                attempt,
                request_bytes,
                estimated_tokens,
                round((time.perf_counter() - started) * 1000),
                exc,
            )
            raise ProviderError(f"Provider request failed: {endpoint}") from exc

    raise ProviderError(f"Provider request failed: {url.split('?')[0]}")


def _is_temporary_network_error(exc: Exception) -> bool:
    """Return whether a network exception is a timeout or connection failure."""

    reason = exc.reason if isinstance(exc, URLError) else exc
    return isinstance(reason, (TimeoutError, ConnectionError))


def _retry_delay(attempt: int, retry_after: str | None) -> float:
    """Compute a bounded delay, honoring numeric Retry-After when supplied."""

    delay = 0.5
    for _ in range(attempt - 1):
        delay *= 2.0
    if retry_after is None:
        return delay
    try:
        server_delay = float(retry_after)
    except ValueError:
        return delay
    if server_delay < 0:
        return 0.0
    if server_delay > 5.0:
        return 5.0
    return server_delay


SCHEMA_JSON = (
    "{\n"
    '  "topics": [{"name": "string", "is_new": true, "evidence": [0]}],\n'
    '  "new_questions": [{"asker": "optional string", "text": "string", "evidence": [0]}],\n'
    '  "answers": [\n'
    '    {"question_ref": "string", "answerer": "optional string", '
    '"answer": "string", "evidence": [0]}\n'
    "  ],\n"
    '  "decisions": [\n'
    '    {"text": "string", "topic": "optional string", "affected": ["string"], "evidence": [0]}\n'
    "  ],\n"
    '  "action_items": [\n'
    '    {"task": "string", "assignee": "optional string", '
    '"deadline_text": "optional string", "evidence": [0]}\n'
    "  ],\n"
    '  "action_updates": [\n'
    '    {"action_ref": "string", "assignee": "optional string", '
    '"deadline_text": "optional string", "status": "optional status", "evidence": [0]}\n'
    "  ],\n"
    '  "unresolved_issues": [{"text": "string", "evidence": [0]}],\n'
    '  "key_takeaways": ["string"],\n'
    '  "contributions": [{"person": "string", "point": "string", "evidence": [0]}]\n'
    "}"
)

# Gemini responseSchema — enforces the exact JSON structure at the API level,
# which is more reliable than prompt-only instructions for structured extraction.
_GEMINI_RESPONSE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "topics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "is_new": {"type": "boolean"},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["name", "is_new", "evidence"],
                "additionalProperties": False,
            },
        },
        "new_questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "asker": {"type": "string"},
                    "text": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["text", "evidence"],
                "additionalProperties": False,
            },
        },
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question_ref": {"type": "string"},
                    "answerer": {"type": "string"},
                    "answer": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["question_ref", "answer", "evidence"],
                "additionalProperties": False,
            },
        },
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "topic": {"type": "string"},
                    "affected": {"type": "array", "items": {"type": "string"}},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["text", "affected", "evidence"],
                "additionalProperties": False,
            },
        },
        "action_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "assignee": {"type": "string"},
                    "deadline_text": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["task", "evidence"],
                "additionalProperties": False,
            },
        },
        "action_updates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action_ref": {"type": "string"},
                    "assignee": {"type": "string"},
                    "deadline_text": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["pending", "done", "cancelled"],
                    },
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["action_ref", "evidence"],
                "additionalProperties": False,
            },
        },
        "unresolved_issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["text", "evidence"],
                "additionalProperties": False,
            },
        },
        "key_takeaways": {"type": "array", "items": {"type": "string"}},
        "contributions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "person": {"type": "string"},
                    "point": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["person", "point", "evidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": [
        "topics",
        "new_questions",
        "answers",
        "decisions",
        "action_items",
        "action_updates",
        "unresolved_issues",
        "key_takeaways",
        "contributions",
    ],
    "additionalProperties": False,
}


def _prompt(chunk: TranscriptChunk, role: str = "general") -> str:
    """Build the constrained extraction prompt for one transcript chunk."""

    transcript = "\n".join(
        f"[{segment.idx}] {segment.speaker}: {segment.text}" for segment in chunk.segments
    )
    role_instruction = {
        "summarizer": "Focus on topics, takeaways, and participant contributions.",
        "decision_agent": "Focus only on explicit decisions and their affected participants.",
        "action_agent": "Focus only on assigned actions, deadlines, and action updates.",
        "risk_agent": "Focus only on unresolved issues, risks, and blockers.",
        "general": "Extract all supported meeting intelligence.",
    }[role]
    return (
        f"You are the {role}. {role_instruction}\n"
        "Return ONLY a valid JSON object matching this exact structure:\n"
        f"{SCHEMA_JSON}\n\n"
        "Rules:\n"
        "- All evidence arrays must contain integer indices of supporting segments.\n"
        "- Use empty arrays when there is no evidence.\n"
        "- Omit optional properties when unknown; do not use null values.\n"
        "- Do not invent facts.\n\n"
        f"Transcript:\n{transcript}"
    )



def _parse_extraction(raw: bytes) -> ChunkExtraction:
    try:
        payload = json.loads(raw)
        if isinstance(payload, dict) and isinstance(payload.get("text"), str):
            payload = json.loads(payload["text"])
        return ChunkExtraction.model_validate(payload)
    except (ValueError, TypeError) as exc:
        raise InvalidProviderOutputError(
            "Provider returned invalid structured extraction JSON"
        ) from exc


@dataclass(frozen=True)
class GeminiExtractor:
    """Extract chunks through the Gemini generateContent API."""

    api_key: str
    model: str
    http_post: HttpPost = _post_json

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Extract one chunk through Gemini."""

        return self._extract_with_prompt(chunk, _prompt(chunk))

    def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
        """Extract one specialist role through Gemini."""

        return self._extract_with_prompt(chunk, _prompt(chunk, role))

    def _extract_with_prompt(self, chunk: TranscriptChunk, prompt: str) -> ChunkExtraction:
        """Send one constrained prompt through Gemini."""

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{quote(self.model, safe='')}:generateContent"
        )
        payload = json.dumps(
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": _GEMINI_RESPONSE_SCHEMA,
                },
            }
        ).encode()
        raw = self.http_post(
            url,
            {
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
            },
            payload,
        )
        try:
            response = json.loads(raw)
            text = response["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("Gemini returned an unexpected response") from exc
        return _parse_extraction(text.encode())


@dataclass(frozen=True)
class GrokExtractor:
    """Extract chunks through the xAI OpenAI-compatible API."""

    api_key: str
    model: str
    http_post: HttpPost = _post_json
    base_url: str = "https://api.x.ai/v1/chat/completions"

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Extract one chunk through Grok."""

        return self._extract_with_prompt(chunk, _prompt(chunk))

    def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
        """Extract one specialist role through Grok."""

        return self._extract_with_prompt(chunk, _prompt(chunk, role))

    def _extract_with_prompt(self, chunk: TranscriptChunk, prompt: str) -> ChunkExtraction:
        """Send one constrained prompt through Grok."""

        payload = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
            }
        ).encode()
        raw = self.http_post(
            self.base_url,
            {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            payload,
        )
        try:
            response = json.loads(raw)
            text = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("Grok returned an unexpected response") from exc
        return _parse_extraction(text.encode())


@dataclass(frozen=True)
class OpenAICompatibleExtractor:
    """Extract chunks through an OpenAI-compatible chat-completions API."""

    api_key: str
    model: str
    base_url: str
    http_post: HttpPost = _post_json

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Extract one chunk through an OpenAI-compatible provider."""

        return self._extract_with_prompt(chunk, _prompt(chunk))

    def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
        """Extract one specialist role through an OpenAI-compatible provider."""

        return self._extract_with_prompt(chunk, _prompt(chunk, role))

    def _extract_with_prompt(self, chunk: TranscriptChunk, prompt: str) -> ChunkExtraction:
        """Send one constrained prompt through an OpenAI-compatible provider."""

        payload = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
            }
        ).encode()
        raw = self.http_post(
            self.base_url,
            {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            payload,
        )
        try:
            response = json.loads(raw)
            text = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(
                "OpenAI-compatible provider returned an unexpected response"
            ) from exc
        return _parse_extraction(text.encode())


class RotatingExtractor:
    """Rotate providers and fail over once when a provider request fails."""

    def __init__(
        self,
        extractors: list[GeminiExtractor | GrokExtractor | OpenAICompatibleExtractor],
    ) -> None:
        if not extractors:
            raise ValueError("At least one extraction provider is required")
        self._extractors = extractors
        self._next = 0

    def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
        """Try each configured provider once, rotating the starting provider."""

        return self._extract_with_rotation(chunk, role=None, split_depth=0)

    def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
        """Run a specialist prompt with provider rotation and failover."""

        return self._extract_with_rotation(chunk, role=role, split_depth=0)

    def _extract_with_rotation(
        self,
        chunk: TranscriptChunk,
        *,
        role: str | None,
        split_depth: int,
    ) -> ChunkExtraction:
        """Try configured providers and subdivide chunks after invalid output."""

        failures: list[str] = []
        invalid_output = False
        for offset in range(len(self._extractors)):
            index = (self._next + offset) % len(self._extractors)
            try:
                extractor = self._extractors[index]
                result = (
                    extractor.extract(chunk)
                    if role is None
                    else extractor.extract_role(chunk, role)
                )
                logger.info(
                    "Extraction succeeded chunk=%d role=%s provider=%s model=%s",
                    chunk.index,
                    role or "full",
                    type(extractor).__name__,
                    getattr(extractor, "model", "unknown"),
                )
                self._next = (index + 1) % len(self._extractors)
                return result
            except InvalidProviderOutputError as exc:
                invalid_output = True
                logger.warning(
                    "Invalid structured output chunk=%d role=%s provider=%s",
                    chunk.index,
                    role or "full",
                    type(self._extractors[index]).__name__,
                )
                failures.append(str(exc))
            except ProviderError as exc:
                failures.append(str(exc))

        if (
            invalid_output
            and split_depth < _MAX_PROVIDER_SPLIT_DEPTH
            and len(chunk.segments) > 1
        ):
            midpoint = len(chunk.segments) // 2
            left_segments = chunk.segments[:midpoint]
            right_segments = chunk.segments[midpoint:]
            logger.warning(
                "Provider output was invalid; splitting transcript chunk %d "
                "(segments=%d split_depth=%d).",
                chunk.index,
                len(chunk.segments),
                split_depth,
            )
            left = self._extract_with_rotation(
                TranscriptChunk(chunk.index, left_segments, chunk.context),
                role=role,
                split_depth=split_depth + 1,
            )
            right_context = [*chunk.context, *left_segments][-2:]
            right = self._extract_with_rotation(
                TranscriptChunk(chunk.index, right_segments, right_context),
                role=role,
                split_depth=split_depth + 1,
            )
            return _combine_extractions(left, right)

        raise ProviderError("All extraction providers failed: " + "; ".join(failures))


def _combine_extractions(
    left: ChunkExtraction, right: ChunkExtraction
) -> ChunkExtraction:
    """Combine extraction results from a subdivided transcript chunk."""

    return ChunkExtraction(
        topics=[*left.topics, *right.topics],
        new_questions=[*left.new_questions, *right.new_questions],
        answers=[*left.answers, *right.answers],
        decisions=[*left.decisions, *right.decisions],
        action_items=[*left.action_items, *right.action_items],
        action_updates=[*left.action_updates, *right.action_updates],
        unresolved_issues=[*left.unresolved_issues, *right.unresolved_issues],
        key_takeaways=[*left.key_takeaways, *right.key_takeaways][:3],
        contributions=[*left.contributions, *right.contributions][:3],
    )


def create_configured_extractor(settings: Settings) -> RotatingExtractor:
    """Create a rotator from configured Google, Groq, and OpenAI credentials."""

    extractors: list[GeminiExtractor | GrokExtractor | OpenAICompatibleExtractor] = []
    for api_key in (
        settings.google_api_key,
        settings.google_api_key_1,
        settings.google_api_key_2,
        settings.google_api_key_3,
        settings.google_api_key_4,
        settings.google_api_key_5,
    ):
        if api_key:
            extractors.append(GeminiExtractor(api_key, settings.gemini_model))
    for api_key in (settings.groq_api_key, settings.groq_api_key1):
        if api_key:
            extractors.append(
                OpenAICompatibleExtractor(
                    api_key,
                    settings.groq_model,
                    "https://api.groq.com/openai/v1/chat/completions",
                )
            )
    if settings.openai_api_key:
        extractors.append(
            OpenAICompatibleExtractor(
                settings.openai_api_key,
                settings.openai_model,
                "https://api.openai.com/v1/chat/completions",
            )
        )
    return RotatingExtractor(extractors)
