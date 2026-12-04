"""Health and authentication endpoint tests."""

from fastapi.testclient import TestClient


def test_health_is_public(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_account_routes_require_a_bearer_token_or_trusted_api_key(
    client: TestClient,
) -> None:
    assert client.get("/v1/meetings").status_code == 401
    assert client.get(
        "/v1/meetings", headers={"X-API-Key": "test-key"}
    ).status_code == 200
