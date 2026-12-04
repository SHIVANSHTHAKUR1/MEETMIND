"""Tests for the account-scoped participant directory."""

from fastapi.testclient import TestClient

PASSWORD = "participant-directory-test-password"


def register(client: TestClient, email: str) -> dict[str, str]:
    """Create an account and return its bearer authorization header."""

    response = client.post(
        "/v1/auth/signup",
        json={"name": "Directory Test", "email": email, "password": PASSWORD},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_meeting_with_participant(
    client: TestClient,
    headers: dict[str, str],
    title: str,
    name: str,
    email: str = "reused@example.com",
) -> None:
    """Create one meeting containing a participant."""

    response = client.post(
        "/v1/meetings",
        headers=headers,
        json={
            "title": title,
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
            "participants": [
                {"name": name, "email": email, "attended": True}
            ],
        },
    )
    assert response.status_code == 201


def test_people_directory_lists_account_history_and_isolates_accounts(
    client: TestClient,
) -> None:
    """Show past participants without returning another account's records."""

    first_headers = register(client, "first-directory@example.com")
    second_headers = register(client, "second-directory@example.com")
    create_meeting_with_participant(client, first_headers, "First meeting", "Alice")
    create_meeting_with_participant(client, first_headers, "Second meeting", "Alice")
    create_meeting_with_participant(
        client, first_headers, "Third meeting", "Carol", "carol@example.com"
    )
    create_meeting_with_participant(client, second_headers, "Other meeting", "Bob")

    first_result = client.get("/v1/people", headers=first_headers)
    second_result = client.get("/v1/people", headers=second_headers)
    searched = client.get(
        "/v1/people?search=ALICE",
        headers=first_headers,
    )
    second_page = client.get(
        "/v1/people?limit=1&offset=1",
        headers=first_headers,
    )

    assert first_result.status_code == 200
    first_person = first_result.json()["items"][0]
    second_person = second_result.json()["items"][0]
    assert first_result.json()["total"] == 2
    assert [item["email"] for item in first_result.json()["items"]] == [
        "reused@example.com",
        "carol@example.com",
    ]
    assert first_person["name"] == "Alice"
    assert first_person["email"] == "reused@example.com"
    assert first_person["meeting_count"] == 2
    assert second_person["name"] == "Bob"
    assert first_person["id"] != second_person["id"]
    assert searched.json()["total"] == 1
    assert second_page.json()["total"] == 2
    assert len(second_page.json()["items"]) == 1
    assert second_page.json()["items"][0]["email"] == "carol@example.com"
    assert client.get("/v1/people").status_code == 401
