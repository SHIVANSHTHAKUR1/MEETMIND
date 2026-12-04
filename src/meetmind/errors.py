"""Domain-level exceptions shared by API and services."""


class MeetMindError(Exception):
    """Base exception for expected application errors."""

    code = "internal_error"
    status_code = 500

    def __init__(self, message: str, *, details: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class UnauthorizedError(MeetMindError):
    """Raised when an API key is missing or invalid."""

    code = "unauthorized"
    status_code = 401


class NotFoundError(MeetMindError):
    """Raised when a requested resource does not exist."""

    code = "not_found"
    status_code = 404


class ConflictError(MeetMindError):
    """Raised when a requested state transition is invalid."""

    code = "invalid_state"
    status_code = 409


class ValidationFailedError(MeetMindError):
    """Raised when a request fails domain validation."""

    code = "validation_error"
    status_code = 400


class TranscriptInvalidError(MeetMindError):
    """Raised when imported transcript data is invalid."""

    code = "transcript_invalid"
    status_code = 422


class ServiceUnavailableError(MeetMindError):
    """Raised when a required external analysis capability is unavailable."""

    code = "service_unavailable"
    status_code = 503


class EmailProviderError(MeetMindError):
    """Raised when an external email provider rejects a delivery request."""

    code = "email_provider_error"
    status_code = 502


class FileTooLargeError(MeetMindError):
    """Raised when an uploaded file exceeds the configured limit."""

    code = "file_too_large"
    status_code = 413


class UnsupportedMediaError(MeetMindError):
    """Raised when an upload is not a supported audio format."""

    code = "unsupported_media"
    status_code = 415
