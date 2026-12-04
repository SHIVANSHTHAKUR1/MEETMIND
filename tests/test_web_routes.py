"""Tests for browser application routes."""

from fastapi.testclient import TestClient


def test_frontend_pages_serve_the_application(client: TestClient) -> None:
    """Return the browser application for each client-side page URL."""

    for path in (
        "/",
        "/login",
        "/signup",
        "/dashboard",
        "/meetings",
        "/participants",
        "/capture",
        "/transcript",
        "/insights",
        "/follow-ups",
        "/settings",
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert "MeetMind" in response.text


def test_unknown_api_route_remains_a_not_found_response(client: TestClient) -> None:
    """Do not let browser page routing catch unknown API paths."""

    response = client.get("/v1/not-a-route")

    assert response.status_code == 404
