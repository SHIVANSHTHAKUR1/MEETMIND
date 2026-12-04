"""Provider adapter and rotation tests."""

import io
import json
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from meetmind.domain.extraction import ChunkExtraction, TopicMention
from meetmind.domain.transcript import TranscriptSegment
from meetmind.processing.providers import (
    GeminiExtractor,
    InvalidProviderOutputError,
    ProviderError,
    RotatingExtractor,
    _parse_extraction,
    _post_json,
)
from meetmind.processing.segmentation import TranscriptChunk


def test_parse_provider_json() -> None:
    result = _parse_extraction(json.dumps({"key_takeaways": ["PostgreSQL"]}).encode())
    assert isinstance(result, ChunkExtraction)
    assert result.key_takeaways == ["PostgreSQL"]


def test_gemini_request_uses_json_schema_for_generate_content() -> None:
    requests: list[tuple[str, dict[str, str], dict[str, object]]] = []

    def fake_post(url: str, headers: dict[str, str], payload: bytes) -> bytes:
        assert "/models/gemini-4-hydrogen:generateContent" in url
        requests.append((url, headers, json.loads(payload)))
        response = {
            "candidates": [
                {"content": {"parts": [{"text": json.dumps({"key_takeaways": ["ok"]})}]}}
            ]
        }
        return json.dumps(response).encode()

    chunk = TranscriptChunk(
        index=0,
        segments=[
            TranscriptSegment(idx=0, speaker="A", start=0, end=1, text="Discuss plan")
        ],
        context=[],
    )
    result = GeminiExtractor(
        "test-key", "gemini-4-hydrogen", http_post=fake_post
    ).extract(chunk)

    url, headers, request_body = requests[0]
    generation_config = request_body["generationConfig"]
    assert result.key_takeaways == ["ok"]
    assert "test-key" not in url
    assert headers["x-goog-api-key"] == "test-key"
    assert isinstance(generation_config, dict)
    assert generation_config["responseJsonSchema"]["type"] == "object"
    assert "responseSchema" not in generation_config
    response_schema = generation_config["responseJsonSchema"]
    assert isinstance(response_schema, dict)
    assert "anyOf" not in json.dumps(response_schema)
    properties = response_schema["properties"]
    assert isinstance(properties, dict)
    questions = properties["new_questions"]
    assert isinstance(questions, dict)
    question_properties = questions["items"]["properties"]
    assert "asker" not in questions["items"]["required"]
    assert question_properties["asker"]["type"] == "string"


def test_rotator_fails_over_and_advances() -> None:
    class Failing:
        def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
            raise ProviderError("temporary failure")

    class Working:
        def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
            return ChunkExtraction(key_takeaways=["ok"])

    rotator = RotatingExtractor([Failing(), Working()])  # type: ignore[list-item]
    chunk = TranscriptChunk(
        index=0,
        segments=[TranscriptSegment(idx=0, speaker="A", start=0, end=1, text="Plan")],
        context=[],
    )
    assert rotator.extract(chunk).key_takeaways == ["ok"]


def test_rotator_splits_chunks_after_invalid_structured_output() -> None:
    class SizeLimited:
        def __init__(self) -> None:
            self.chunk_sizes: list[int] = []

        def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
            return self._extract(chunk)

        def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
            return self._extract(chunk)

        def _extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
            self.chunk_sizes.append(len(chunk.segments))
            if len(chunk.segments) > 1:
                raise InvalidProviderOutputError("invalid test response")
            return ChunkExtraction(
                topics=[
                    TopicMention(name=f"segment-{segment.idx}")
                    for segment in chunk.segments
                ]
            )

    provider = SizeLimited()
    chunk = TranscriptChunk(
        index=0,
        segments=[
            TranscriptSegment(
                idx=index,
                speaker="A",
                start=index,
                end=index + 1,
                text=f"Segment {index}",
            )
            for index in range(4)
        ],
        context=[],
    )

    result = RotatingExtractor([provider]).extract_role(  # type: ignore[list-item]
        chunk, "summarizer"
    )

    assert provider.chunk_sizes == [4, 2, 1, 1, 2, 1, 1]
    assert [topic.name for topic in result.topics] == [
        "segment-0",
        "segment-1",
        "segment-2",
        "segment-3",
    ]


def test_rotator_does_not_split_after_provider_request_failure() -> None:
    class Unauthorized:
        def __init__(self) -> None:
            self.chunk_sizes: list[int] = []

        def extract(self, chunk: TranscriptChunk) -> ChunkExtraction:
            self.chunk_sizes.append(len(chunk.segments))
            raise ProviderError("Provider request failed (HTTP 401)")

        def extract_role(self, chunk: TranscriptChunk, role: str) -> ChunkExtraction:
            return self.extract(chunk)

    provider = Unauthorized()
    chunk = TranscriptChunk(
        index=0,
        segments=[
            TranscriptSegment(
                idx=index,
                speaker="A",
                start=index,
                end=index + 1,
                text=f"Segment {index}",
            )
            for index in range(4)
        ],
        context=[],
    )

    with pytest.raises(ProviderError, match="HTTP 401"):
        RotatingExtractor([provider]).extract_role(  # type: ignore[list-item]
            chunk, "summarizer"
        )

    assert provider.chunk_sizes == [4]


def test_rotator_rejects_empty_configuration() -> None:
    with pytest.raises(ValueError, match="At least one"):
        RotatingExtractor([])


@pytest.mark.parametrize("status", [400, 401])
def test_provider_http_error_does_not_log_provider_response_body(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    """Avoid logging provider response bodies that may echo credentials."""
    attempts = 0

    def reject_request(*args: object, **kwargs: object) -> None:
        nonlocal attempts
        attempts += 1
        raise HTTPError(
            "https://provider.test/completions",
            status,
            "Provider error",
            hdrs=None,
            fp=io.BytesIO(b"private provider response content"),
        )

    monkeypatch.setattr("meetmind.processing.providers.urlopen", reject_request)
    with pytest.raises(ProviderError, match=f"HTTP {status}"):
        _post_json("https://provider.test/completions?key=private-value", {}, b"{}")

    assert attempts == 1
    assert "private provider response content" not in caplog.text
    assert "private-value" not in caplog.text


def test_post_json_retries_transient_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    delays: list[float] = []

    def flaky_request(*args: object, **kwargs: object) -> io.BytesIO:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise HTTPError(
                "https://provider.test/completions",
                503,
                "Unavailable",
                hdrs={"Retry-After": "0"},
                fp=io.BytesIO(b"temporary failure"),
            )
        return io.BytesIO(b'{"ok":true}')

    monkeypatch.setattr("meetmind.processing.providers.urlopen", flaky_request)
    monkeypatch.setattr(
        "meetmind.processing.providers.time.sleep", lambda delay: delays.append(delay)
    )

    assert _post_json("https://provider.test/completions", {}, b"{}") == b'{"ok":true}'
    assert attempts == 2
    assert delays == [0.0]


def test_post_json_retries_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def flaky_request(*args: object, **kwargs: object) -> io.BytesIO:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("read timed out")
        return io.BytesIO(b"ok")

    monkeypatch.setattr("meetmind.processing.providers.urlopen", flaky_request)
    monkeypatch.setattr("meetmind.processing.providers.time.sleep", lambda _: None)

    assert _post_json("https://provider.test/completions", {}, b"{}") == b"ok"
    assert attempts == 2


def test_post_json_sets_meetmind_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    def accept_request(request: Request, timeout: float) -> io.BytesIO:
        assert request.get_header("User-agent") == "MeetMind/0.1.0"
        return io.BytesIO(b"ok")

    monkeypatch.setattr("meetmind.processing.providers.urlopen", accept_request)

    assert _post_json("https://provider.test/completions", {}, b"{}") == b"ok"


def test_post_json_logs_safe_request_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    messages: list[str] = []
    payload = b'{"transcript":"private transcript"}'

    def accept_request(request: Request, timeout: float) -> io.BytesIO:
        return io.BytesIO(b"ok")

    monkeypatch.setattr("meetmind.processing.providers.urlopen", accept_request)
    monkeypatch.setattr(
        "meetmind.processing.providers.logger.info",
        lambda message, *args: messages.append(message % args),
    )

    assert _post_json(
        "https://provider.test/completions?key=private-value", {}, payload
    ) == b"ok"

    log_message = "\n".join(messages)
    assert "request_bytes=" in log_message
    assert "approx_request_tokens=" in log_message
    assert "latency_ms=" in log_message
    assert "private transcript" not in log_message
    assert "private-value" not in log_message
