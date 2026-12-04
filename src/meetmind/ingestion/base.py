"""Interfaces for external meeting-ingestion providers."""

from pathlib import Path
from typing import Protocol
from uuid import UUID

from meetmind.domain.transcript import Transcript


class AudioTranscriber(Protocol):
    """Capability required to convert stored audio into a transcript."""

    def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
        """Transcribe one stored audio file."""
