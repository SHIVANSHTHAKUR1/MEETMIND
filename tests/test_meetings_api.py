"""Meeting and transcript API integration tests."""

from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from meetmind.db.models import Meeting
from meetmind.domain.enums import MeetingStatus
from meetmind.domain.extraction import ChunkExtraction
from meetmind.domain.transcript import Transcript
from meetmind.processing.agent import CallableExtractor
from meetmind.processing.providers import ProviderError


def test_create_import_and_read_transcript(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Planning",
            "held_at": "2026-10-07T18:00:00+05:30",
            "source": "import",
            "participants": [
                {"name": "Alex", "email": "Alex@example.com", "attended": True},
                {"name": "Jordan", "email": "Jordan@example.com", "attended": False},
            ],
        },
    )
    assert meeting.status_code == 201
    meeting_id = meeting.json()["id"]
    assert meeting.json()["status"] == "CREATED"
    expected_utc = "2026-10-07T12:30:00Z"
    assert meeting.json()["held_at"] == expected_utc
    with client.app.state.session_factory() as session:
        stored_meeting = session.get(Meeting, UUID(meeting_id))
        assert stored_meeting is not None
        assert stored_meeting.held_at == datetime(2026, 10, 7, 12, 30)
    meeting_list = client.get("/v1/meetings", headers=headers)
    assert meeting_list.json()["items"][0]["held_at"] == expected_utc

    imported = client.post(
        f"/v1/meetings/{meeting_id}/transcript",
        headers=headers,
        json={
            "segments": [
                {
                    "speaker": "Alex",
                    "start": 0,
                    "end": 2,
                    "text": "We need to finalize the database.",
                },
                {
                    "speaker": "Jordan",
                    "start": 2.1,
                    "end": 4,
                    "text": "Should we use PostgreSQL?",
                },
            ]
        },
    )
    assert imported.status_code == 201
    assert imported.json() == {"segment_count": 2}

    transcript = client.get(f"/v1/meetings/{meeting_id}/transcript", headers=headers)
    assert transcript.status_code == 200
    assert transcript.json()["total"] == 2
    assert transcript.json()["items"][0]["person_id"] is not None

    details = client.get(f"/v1/meetings/{meeting_id}", headers=headers)
    assert details.status_code == 200
    assert details.json()["status"] == "TRANSCRIBED"


def test_transcript_validation_and_authentication(client: TestClient) -> None:
    response = client.get("/v1/meetings")
    assert response.status_code == 401

    created = client.post(
        "/v1/meetings",
        headers={"X-API-Key": "test-key"},
        json={
            "title": "Invalid transcript test",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
        },
    )
    meeting_id = created.json()["id"]
    invalid = client.post(
        f"/v1/meetings/{meeting_id}/transcript",
        headers={"X-API-Key": "test-key"},
        json={"segments": [{"speaker": "A", "start": 3, "end": 1, "text": "bad"}]},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "transcript_invalid"


def test_transcript_import_rejects_unknown_fields(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    created = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Strict transcript test",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
        },
    )

    response = client.post(
        f"/v1/meetings/{created.json()['id']}/transcript",
        headers=headers,
        json={
            "segments": [
                {
                    "speaker": "A",
                    "start": 0,
                    "end": 1,
                    "text": "valid",
                    "unexpected": "rejected",
                }
            ]
        },
    )

    assert response.status_code == 422


def test_agentcall_events_build_a_live_transcript(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    created = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "AgentCall meeting",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "agentcall",
        },
    )
    meeting_id = created.json()["id"]

    event = client.post(
        f"/v1/meetings/{meeting_id}/agentcall/events",
        headers=headers,
        json={
            "type": "transcript",
            "speaker": "AgentCall participant",
            "start": 0,
            "end": 2,
            "text": "The meeting has started.",
        },
    )
    assert event.status_code == 202
    assert event.json()["segment_index"] == 0

    ended = client.post(
        f"/v1/meetings/{meeting_id}/agentcall/events",
        headers=headers,
        json={"type": "ended"},
    )
    assert ended.status_code == 202
    assert ended.json()["status"] == "transcribed"

    transcript = client.get(
        f"/v1/meetings/{meeting_id}/transcript", headers=headers
    )
    assert transcript.json()["total"] == 1


def test_agentcall_leave_requests_provider_exit_and_keeps_transcript(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = {"X-API-Key": "test-key"}
    created = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "AgentCall leave",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "agentcall",
        },
    )
    meeting_id = created.json()["id"]
    client.post(
        f"/v1/meetings/{meeting_id}/agentcall/events",
        headers=headers,
        json={
            "type": "transcript",
            "speaker": "Alex",
            "start": 0,
            "end": 2,
            "text": "Keep this transcript.",
        },
    )
    with client.app.state.session_factory() as session:
        meeting = session.get(Meeting, UUID(meeting_id))
        meeting.external_ref = "call-test"
        session.commit()

    calls: list[str] = []
    monkeypatch.setattr(
        "meetmind.api.routes.meetings.end_agentcall_call",
        lambda settings, call_id: calls.append(call_id),
    )

    response = client.post(
        f"/v1/meetings/{meeting_id}/agentcall/leave",
        headers=headers,
    )
    transcript = client.get(
        f"/v1/meetings/{meeting_id}/transcript",
        headers=headers,
    )

    assert response.status_code == 202
    assert response.json()["status"] == "ending"
    assert calls == ["call-test"]
    assert transcript.json()["items"][0]["text"] == "Keep this transcript."


def test_agentcall_leave_recovers_saved_transcript_after_watcher_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "AgentCall recovery",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "agentcall",
        },
    ).json()
    meeting_id = meeting["id"]
    client.post(
        f"/v1/meetings/{meeting_id}/agentcall/events",
        headers=headers,
        json={
            "type": "transcript",
            "speaker": "Alex",
            "start": 0,
            "end": 2,
            "text": "Saved before the watcher disconnected.",
        },
    )
    with client.app.state.session_factory() as session:
        row = session.get(Meeting, UUID(meeting_id))
        row.external_ref = "call-test"
        row.status = MeetingStatus.FAILED
        row.error = "AgentCall watcher disconnected."
        session.commit()

    monkeypatch.setattr(
        "meetmind.api.routes.meetings.end_agentcall_call",
        lambda settings, call_id: None,
    )

    response = client.post(
        f"/v1/meetings/{meeting_id}/agentcall/leave",
        headers=headers,
    )
    details = client.get(f"/v1/meetings/{meeting_id}", headers=headers)
    transcript = client.get(
        f"/v1/meetings/{meeting_id}/transcript",
        headers=headers,
    )

    assert response.status_code == 202
    assert response.json()["status"] == "ended"
    assert details.json()["status"] == "TRANSCRIBED"
    assert transcript.json()["items"][0]["text"] == "Saved before the watcher disconnected."
    with client.app.state.session_factory() as session:
        row = session.get(Meeting, UUID(meeting_id))
        assert row.error is None


def test_transcript_segment_can_be_corrected_before_analysis(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Transcript correction",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
        },
    ).json()
    client.post(
        f"/v1/meetings/{meeting['id']}/transcript",
        headers=headers,
        json={
            "segments": [
                {"speaker": "Alex", "start": 0, "end": 2, "text": "We will lunch."}
            ]
        },
    )
    segment_id = client.get(
        f"/v1/meetings/{meeting['id']}/transcript", headers=headers
    ).json()["items"][0]["id"]

    updated = client.patch(
        f"/v1/meetings/{meeting['id']}/transcript/{segment_id}",
        headers=headers,
        json={"text": "We will launch."},
    )
    persisted = client.get(
        f"/v1/meetings/{meeting['id']}/transcript", headers=headers
    )

    assert updated.status_code == 200
    assert updated.json()["text"] == "We will launch."
    assert persisted.json()["items"][0]["text"] == "We will launch."


def test_transcript_segment_cannot_be_edited_after_analysis_starts(
    client: TestClient,
) -> None:
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Locked transcript",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
        },
    ).json()
    client.post(
        f"/v1/meetings/{meeting['id']}/transcript",
        headers=headers,
        json={
            "segments": [
                {"speaker": "Alex", "start": 0, "end": 2, "text": "Original text"}
            ]
        },
    )
    segment_id = client.get(
        f"/v1/meetings/{meeting['id']}/transcript", headers=headers
    ).json()["items"][0]["id"]
    with client.app.state.session_factory() as session:
        row = session.get(Meeting, UUID(meeting["id"]))
        row.status = MeetingStatus.ANALYZING
        session.commit()

    response = client.patch(
        f"/v1/meetings/{meeting['id']}/transcript/{segment_id}",
        headers=headers,
        json={"text": "Changed text"},
    )

    assert response.status_code == 409


def test_analyze_meeting_runs_tracked_job(client: TestClient) -> None:
    client.app.state.analysis_extractor = CallableExtractor(
        lambda _: ChunkExtraction(key_takeaways=["Database decision"])
    )
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Analysis API",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
            "participants": [
                {"name": "A", "email": "a@example.com", "attended": True}
            ],
        },
    )
    meeting_id = meeting.json()["id"]
    client.post(
        f"/v1/meetings/{meeting_id}/transcript",
        headers=headers,
        json={
            "segments": [
                {"speaker": "A", "start": 0, "end": 1, "text": "We chose PostgreSQL."}
            ]
        },
    )

    response = client.post(f"/v1/meetings/{meeting_id}/analyze", headers=headers)

    assert response.status_code == 202
    assert response.json()["status"] == "queued"

    knowledge = client.get(f"/v1/meetings/{meeting_id}/knowledge", headers=headers)
    assert knowledge.status_code == 200
    assert knowledge.json()["meeting_id"] == meeting_id
    assert knowledge.json()["run_id"]
    assert knowledge.json()["topics"] == []
    assert knowledge.json()["takeaways"] == ["Database decision"]

    drafts = client.get(f"/v1/meetings/{meeting_id}/emails", headers=headers)
    assert drafts.status_code == 200
    assert len(drafts.json()) == 1
    assert drafts.json()[0]["kind"] == "present"
    assert "Database decision" in drafts.json()[0]["body_text"]


def test_analysis_provider_failure_returns_a_persisted_failed_job(
    client: TestClient,
) -> None:
    """Keep provider failures visible as failed jobs instead of HTTP 500s."""

    def fail_extraction(_: object) -> ChunkExtraction:
        raise ProviderError("All configured providers failed.")

    client.app.state.analysis_extractor = CallableExtractor(fail_extraction)
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Provider failure",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
        },
    )
    meeting_id = meeting.json()["id"]
    client.post(
        f"/v1/meetings/{meeting_id}/transcript",
        headers=headers,
        json={
            "segments": [
                {"speaker": "A", "start": 0, "end": 1, "text": "Test transcript."}
            ]
        },
    )

    response = client.post(f"/v1/meetings/{meeting_id}/analyze", headers=headers)

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    job = client.get(f"/v1/jobs/{response.json()['id']}", headers=headers)
    assert job.json()["status"] == "failed"
    assert job.json()["error"] == "All configured providers failed."
    details = client.get(f"/v1/meetings/{meeting_id}", headers=headers)
    assert details.json()["status"] == "FAILED"
    drafts = client.get(f"/v1/meetings/{meeting_id}/emails", headers=headers)
    assert drafts.status_code == 200
    assert drafts.json() == []

def test_audio_upload_stores_file_and_queues_transcription(client: TestClient) -> None:
    class FakeTranscriber:
        def transcribe(self, audio_path: Path, *, meeting_id: UUID) -> Transcript:
            assert audio_path.is_file()
            return Transcript(
                segments=[
                    {
                        "idx": 0,
                        "speaker": "Speaker 1",
                        "start": 0,
                        "end": 1,
                        "text": "Audio is ready.",
                    }
                ]
            )

    client.app.state.transcriber = FakeTranscriber()
    headers = {"X-API-Key": "test-key"}
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Audio upload",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "upload",
        },
    )
    meeting_id = meeting.json()["id"]

    response = client.post(
        f"/v1/meetings/{meeting_id}/audio",
        headers=headers,
        files={"file": ("meeting.wav", b"RIFF-test-audio", "audio/wav")},
    )

    assert response.status_code == 202
    assert response.json()["type"] == "transcribe"
    assert response.json()["status"] == "queued"
    details = client.get(f"/v1/meetings/{meeting_id}", headers=headers)
    assert details.json()["status"] == "TRANSCRIBED"
