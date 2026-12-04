"""Meeting lifecycle transition rules."""

from meetmind.domain.enums import MeetingStatus

_TRANSITIONS: dict[MeetingStatus, frozenset[MeetingStatus]] = {
    MeetingStatus.CREATED: frozenset({MeetingStatus.TRANSCRIBING, MeetingStatus.TRANSCRIBED}),
    MeetingStatus.TRANSCRIBING: frozenset({MeetingStatus.TRANSCRIBED, MeetingStatus.FAILED}),
    MeetingStatus.TRANSCRIBED: frozenset({MeetingStatus.ANALYZING}),
    MeetingStatus.ANALYZING: frozenset({MeetingStatus.ANALYZED, MeetingStatus.FAILED}),
    MeetingStatus.ANALYZED: frozenset({MeetingStatus.ANALYZING, MeetingStatus.NOTIFIED}),
    MeetingStatus.NOTIFIED: frozenset(),
    MeetingStatus.FAILED: frozenset({MeetingStatus.TRANSCRIBING, MeetingStatus.ANALYZING}),
}


def can_transition(current: MeetingStatus, target: MeetingStatus) -> bool:
    """Return whether a meeting may move from current to target state."""

    return target in _TRANSITIONS[current]
