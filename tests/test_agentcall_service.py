"""AgentCall provider lifecycle tests using a scripted WebSocket."""

import asyncio
import json
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.api.schemas.meetings import MeetingCreate
from meetmind.config import Settings
from meetmind.db.models import Meeting, TranscriptSegment
from meetmind.domain.enums import JobStatus, JobType, MeetingStatus
from meetmind.services.agentcall import run_agentcall_watch
from meetmind.services.jobs import create_job, get_job
from meetmind.services.meetings import create_meeting


class ScriptedSocket:
    """Async iterator over scripted provider event payloads."""

    def __init__(self, events: list[dict[str, object]]) -> None:
        self._events = iter(json.dumps(event) for event in events)

    async def __aenter__(self) -> "ScriptedSocket":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def __aiter__(self) -> "ScriptedSocket":
        return self

    async def __anext__(self) -> str:
        try:
            return next(self._events)
        except StopIteration:
            raise StopAsyncIteration from None


def test_agentcall_watch_persists_call_join_and_final_transcript(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Persist confirmed bot presence and transcript events from the provider stream."""

    meeting = create_meeting(
        session,
        MeetingCreate(
            title="AgentCall lifecycle",
            held_at="2026-12-04T10:00:00Z",
            source="agentcall",
        ),
    )
    meeting.status = MeetingStatus.TRANSCRIBING
    job = create_job(session, JobType.AGENTCALL_WATCH, meeting.id)
    session.commit()

    socket = ScriptedSocket(
        [
            {"event": "call.state", "status": "bot_joining"},
            {"event": "call.bot_ready"},
            {
                "event": "transcript.final",
                "speaker": {"name": "Alex"},
                "text": "The release is ready.",
                "timestamp": "2026-12-04T10:00:02Z",
            },
            {"event": "call.ended"},
        ]
    )
    monkeypatch.setattr(
        "meetmind.services.agentcall._create_call",
        lambda settings, meet_url, bot_name: {
            "call_id": "call-test",
            "ws_url": "wss://agentcall.test/v1/calls/call-test/ws",
        },
    )
    monkeypatch.setitem(sys.modules, "websockets", SimpleNamespace(connect=lambda _: socket))

    asyncio.run(
        run_agentcall_watch(
            client.app.state.session_factory,
            job.id,
            meeting.id,
            Settings(agentcall_api_key="test-key"),
            "https://meet.google.com/test-room",
            "MeetMind",
        )
    )

    with client.app.state.session_factory() as verification:
        persisted_meeting = verification.get(Meeting, meeting.id)
        persisted_job = get_job(verification, job.id)
        transcript = verification.execute(
            select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id)
        ).scalars().all()

    assert persisted_meeting.external_ref == "call-test"
    assert persisted_meeting.agentcall_joined_at is not None
    assert persisted_meeting.status is MeetingStatus.TRANSCRIBED
    assert persisted_job.status is JobStatus.SUCCEEDED
    assert [segment.text for segment in transcript] == ["The release is ready."]
