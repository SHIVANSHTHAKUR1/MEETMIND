"""Email draft API tests."""

from fastapi.testclient import TestClient

from meetmind.domain.extraction import ChunkExtraction
from meetmind.errors import EmailProviderError
from meetmind.processing.agent import CallableExtractor


def test_email_routes_generate_and_list_drafts(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    client.app.state.analysis_extractor = CallableExtractor(
        lambda _: ChunkExtraction(key_takeaways=["Review the plan."])
    )
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Email API",
            "held_at": "2026-10-01T10:00:00Z",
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
        json={"segments": [{"speaker": "A", "start": 0, "end": 1, "text": "Ready"}]},
    )
    client.post(f"/v1/meetings/{meeting_id}/analyze", headers=headers)

    generated = client.post(
        f"/v1/meetings/{meeting_id}/emails/generate", headers=headers
    )
    listed = client.get(f"/v1/meetings/{meeting_id}/emails", headers=headers)

    assert generated.status_code == 202
    assert generated.json()[0]["status"] == "draft"
    assert generated.json()[0]["person_id"]
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_email_route_allows_edit_and_approval(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    client.app.state.analysis_extractor = CallableExtractor(
        lambda _: ChunkExtraction(key_takeaways=["Review the plan."])
    )
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Approval API",
            "held_at": "2026-10-01T10:00:00Z",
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
        json={"segments": [{"speaker": "A", "start": 0, "end": 1, "text": "Ready"}]},
    )
    client.post(f"/v1/meetings/{meeting_id}/analyze", headers=headers)
    generated = client.post(
        f"/v1/meetings/{meeting_id}/emails/generate", headers=headers
    )
    delivery_id = generated.json()[0]["id"]

    updated = client.patch(
        f"/v1/meetings/{meeting_id}/emails/{delivery_id}",
        headers=headers,
        json={"subject": "Reviewed subject", "approved": True},
    )

    assert updated.status_code == 200
    assert updated.json()["subject"] == "Reviewed subject"
    assert updated.json()["approved_at"] is not None


def test_email_send_route_requires_configured_sender(client: TestClient) -> None:
    headers = {"X-API-Key": "test-key"}
    client.app.state.analysis_extractor = CallableExtractor(
        lambda _: ChunkExtraction(key_takeaways=["Review the plan."])
    )
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Send API",
            "held_at": "2026-10-01T10:00:00Z",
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
        json={"segments": [{"speaker": "A", "start": 0, "end": 1, "text": "Ready"}]},
    )
    client.post(f"/v1/meetings/{meeting_id}/analyze", headers=headers)
    generated = client.post(
        f"/v1/meetings/{meeting_id}/emails/generate", headers=headers
    )
    delivery_id = generated.json()[0]["id"]
    client.patch(
        f"/v1/meetings/{meeting_id}/emails/{delivery_id}",
        headers=headers,
        json={"approved": True},
    )

    response = client.post(
        f"/v1/meetings/{meeting_id}/emails/{delivery_id}/send",
        headers=headers,
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"


def test_email_send_route_returns_provider_error_without_stack_trace(
    client: TestClient,
) -> None:
    class FailingSender:
        def send(
            self,
            *,
            recipient: str,
            subject: str,
            body_text: str,
            body_html: str,
        ) -> None:
            raise EmailProviderError(
                "Gmail OAuth token refresh failed (HTTP 400: invalid_grant)."
            )

    headers = {"X-API-Key": "test-key"}
    client.app.state.analysis_extractor = CallableExtractor(
        lambda _: ChunkExtraction(key_takeaways=["Review the plan."])
    )
    client.app.state.email_sender = FailingSender()
    meeting = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": "Gmail provider failure",
            "held_at": "2026-10-01T10:00:00Z",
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
        json={"segments": [{"speaker": "A", "start": 0, "end": 1, "text": "Ready"}]},
    )
    client.post(f"/v1/meetings/{meeting_id}/analyze", headers=headers)
    drafts = client.get(f"/v1/meetings/{meeting_id}/emails", headers=headers)
    delivery_id = drafts.json()[0]["id"]
    client.patch(
        f"/v1/meetings/{meeting_id}/emails/{delivery_id}",
        headers=headers,
        json={"approved": True},
    )

    response = client.post(
        f"/v1/meetings/{meeting_id}/emails/{delivery_id}/send",
        headers=headers,
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "email_provider_error"
    assert "invalid_grant" in response.json()["error"]["message"]
