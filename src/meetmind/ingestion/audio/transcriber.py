"""Audio transcription provider adapters."""

import json
import mimetypes
from collections.abc import Callable
from pathlib import Path
from typing import cast
from urllib.request import Request, urlopen
from uuid import UUID

from meetmind.config import Settings
from meetmind.domain.transcript import Transcript, TranscriptSegment
from meetmind.errors import ServiceUnavailableError
from meetmind.ingestion.base import AudioTranscriber

HttpPost = Callable[[str, dict[str, str], bytes], bytes]


def _post_multipart(url: str, headers: dict[str, str], body: bytes) -> bytes:
    """Send one multipart request using the standard library."""

    request = Request(url, data=body, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=120) as response:
            return cast(bytes, response.read())
    except Exception as exc:
        raise ServiceUnavailableError("Speech-to-text provider request failed.") from exc


def _multipart_body(
    audio_path: Path, *, model: str, language: str | None
) -> tuple[bytes, str]:
    """Build a bounded multipart request body for the transcription API."""

    boundary = f"meetmind-{UUID(int=0).hex}"
    content_type = mimetypes.guess_type(audio_path.name)[0] or "application/octet-stream"
    audio = audio_path.read_bytes()
    fields = [("model", model), ("response_format", "verbose_json")]
    if language:
        fields.append(("language", language))
    parts: list[bytes] = []
    for name, value in fields:
        parts.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode(),
                b"\r\n",
            ]
        )
    parts.extend(
        [
            f"--{boundary}\r\n".encode(),
            (
                f'Content-Disposition: form-data; name="file"; '
                f'filename="{audio_path.name}"\r\n'
            ).encode(),
            f"Content-Type: {content_type}\r\n\r\n".encode(),
            audio,
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
    )
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class GroqAudioTranscriber:
    """Transcribe audio through Groq's OpenAI-compatible Whisper endpoint."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        language: str | None = None,
        http_post: HttpPost = _post_multipart,
        endpoint: str = "https://api.groq.com/openai/v1/audio/transcriptions",
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._language = language
        self._http_post = http_post
        self._endpoint = endpoint

    def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
        """Transcribe one audio file into timestamped validated segments."""

        del meeting_id
        body, content_type = _multipart_body(
            audio_path, model=self._model, language=self._language
        )
        raw = self._http_post(
            self._endpoint,
            {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": content_type,
            },
            body,
        )
        try:
            payload = json.loads(raw)
            segments = payload["segments"]
            return Transcript(
                segments=[
                    TranscriptSegment(
                        idx=index,
                        speaker="Unknown",
                        start=item["start"],
                        end=item["end"],
                        text=item["text"].strip(),
                    )
                    for index, item in enumerate(segments)
                ]
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ServiceUnavailableError(
                "Speech-to-text provider returned an invalid transcript."
            ) from exc


class RotatingAudioTranscriber:
    """Rotate configured Groq credentials when transcription requests fail."""

    def __init__(self, transcribers: list[AudioTranscriber]) -> None:
        if not transcribers:
            raise ValueError("At least one transcription provider is required")
        self._transcribers = transcribers
        self._next = 0

    def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
        """Try each configured transcriber once, advancing after success."""

        failures: list[str] = []
        for offset in range(len(self._transcribers)):
            index = (self._next + offset) % len(self._transcribers)
            try:
                result = self._transcribers[index].transcribe(
                    audio_path, meeting_id=meeting_id
                )
                self._next = (index + 1) % len(self._transcribers)
                return result
            except ServiceUnavailableError as exc:
                failures.append(str(exc))
        raise ServiceUnavailableError(
            "All speech-to-text providers failed: " + "; ".join(failures)
        )


def create_configured_transcriber(settings: Settings) -> RotatingAudioTranscriber:
    """Create a Groq transcription rotator from configured credentials."""

    transcribers: list[AudioTranscriber] = [
        GroqAudioTranscriber(
            api_key,
            settings.groq_stt_model,
            language=settings.groq_stt_language,
        )
        for api_key in (settings.groq_api_key, settings.groq_api_key1)
        if api_key
    ]
    return RotatingAudioTranscriber(transcribers)


class UnsupportedAudioTranscriber:
    """Explicit adapter used until an actual speech-to-text provider is configured."""

    def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
        """Reject transcription instead of silently producing an empty transcript."""

        raise RuntimeError(
            f"No audio transcription provider is configured for {audio_path.name}."
        )


__all__ = [
    "AudioTranscriber",
    "GroqAudioTranscriber",
    "RotatingAudioTranscriber",
    "UnsupportedAudioTranscriber",
    "create_configured_transcriber",
]
