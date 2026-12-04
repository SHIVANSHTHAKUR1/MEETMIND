"""Domain enumerations stored as portable strings in the database."""

from enum import StrEnum


class MeetingSource(StrEnum):
    """Supported meeting input sources."""

    UPLOAD = "upload"
    AGENTCALL = "agentcall"
    IMPORT = "import"


class MeetingStatus(StrEnum):
    """Meeting processing lifecycle states."""

    CREATED = "CREATED"
    TRANSCRIBING = "TRANSCRIBING"
    TRANSCRIBED = "TRANSCRIBED"
    ANALYZING = "ANALYZING"
    ANALYZED = "ANALYZED"
    NOTIFIED = "NOTIFIED"
    FAILED = "FAILED"


class ActionStatus(StrEnum):
    """Action item lifecycle states."""

    PENDING = "pending"
    DONE = "done"
    CANCELLED = "cancelled"


class QuestionStatus(StrEnum):
    """Question resolution states."""

    ANSWERED = "answered"
    OPEN = "open"


class JobType(StrEnum):
    """Asynchronous job types."""

    TRANSCRIBE = "transcribe"
    ANALYZE = "analyze"
    PERSONALIZE = "personalize"
    AGENTCALL_WATCH = "agentcall_watch"


class JobStatus(StrEnum):
    """Asynchronous job states."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DeliveryStatus(StrEnum):
    """Email delivery states."""

    DRAFT = "draft"
    SENT = "sent"
    FAILED = "failed"


class AttendanceSource(StrEnum):
    """Sources of attendance information."""

    MANUAL = "manual"
    AGENTCALL = "agentcall"
    INFERRED = "inferred"


class AttendanceKind(StrEnum):
    """Personalization audience kinds."""

    PRESENT = "present"
    ABSENT = "absent"
