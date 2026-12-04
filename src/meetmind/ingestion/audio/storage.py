"""Safe local storage for uploaded meeting audio."""

from collections.abc import Iterable
from pathlib import Path
from uuid import UUID, uuid4

from meetmind.errors import FileTooLargeError, UnsupportedMediaError

SUPPORTED_AUDIO_EXTENSIONS = frozenset({"wav", "mp3", "m4a", "flac", "ogg", "webm"})
MAX_READ_SIZE = 1024 * 1024


def audio_extension(filename: str, content_type: str | None) -> str:
    """Validate and return a normalized supported audio extension."""

    extension = Path(filename).suffix.lower().lstrip(".")
    if extension not in SUPPORTED_AUDIO_EXTENSIONS:
        raise UnsupportedMediaError("Audio format is not supported.")
    if content_type and not (
        content_type.startswith("audio/") or content_type == "application/ogg"
    ):
        raise UnsupportedMediaError("Uploaded content type is not audio.")
    return extension


def audio_path(root: str, meeting_id: UUID, extension: str) -> Path:
    """Build a non-user-controlled path for one meeting's audio."""

    return Path(root) / str(meeting_id) / f"{uuid4().hex}.{extension}"


def write_audio(path: Path, chunks: Iterable[bytes], max_bytes: int) -> int:
    """Write validated chunks and return the number of stored bytes."""

    path.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        with path.open("wb") as output:
            for chunk in chunks:
                total += len(chunk)
                if total > max_bytes:
                    raise FileTooLargeError("Uploaded audio exceeds the configured size limit.")
                output.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return total
