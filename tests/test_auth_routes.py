"""Account authentication and meeting isolation tests."""

from uuid import UUID

from fastapi.testclient import TestClient

from meetmind.db.models import Delivery, Job
from meetmind.domain.enums import DeliveryStatus, JobStatus, JobType

PASSWORD = "demo-passphrase-2026!"


def register(client: TestClient, email: str) -> dict[str, str]:
    """Create one test account and return its bearer header."""

    response = client.post(
        "/v1/auth/signup",
        json={"name": "Test Account", "email": email, "password": PASSWORD},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_signup_and_login_issue_account_tokens(client: TestClient) -> None:
    headers = register(client, "first@example.com")
    assert headers["Authorization"].startswith("Bearer ")

    response = client.post(
        "/v1/auth/login",
        json={"email": "FIRST@example.com", "password": PASSWORD},
    )

    assert response.status_code == 200
    assert response.json()["account"]["email"] == "first@example.com"
    assert response.json()["access_token"]
    assert client.get("/v1/meetings", headers=headers).status_code == 200


def test_account_tokens_isolate_meetings_and_trusted_api_key_stays_owner_scoped(
    client: TestClient,
) -> None:
    first_headers = register(client, "first@example.com")
    second_headers = register(client, "second@example.com")
    first_meeting = client.post(
        "/v1/meetings",
        headers=first_headers,
        json={
            "title": "First account meeting",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
            "participants": [
                {"name": "Same Person", "email": "same@example.com", "attended": True}
            ],
        },
    )
    first_meeting_body = first_meeting.json()
    second_meeting = client.post(
        "/v1/meetings",
        headers=second_headers,
        json={
            "title": "Second account meeting",
            "held_at": "2026-10-07T10:00:00Z",
            "source": "import",
            "participants": [
                {"name": "Same Person", "email": "same@example.com", "attended": True}
            ],
        },
    )
    second_meeting_body = second_meeting.json()
    with client.app.state.session_factory() as session:
        delivery = Delivery(
            meeting_id=UUID(first_meeting_body["id"]),
            person_id=UUID(first_meeting_body["participants"][0]["id"]),
            kind="present",
            subject="Private subject",
            body_text="Private body",
            body_html="<p>Private body</p>",
            status=DeliveryStatus.DRAFT,
        )
        job = Job(
            meeting_id=UUID(first_meeting_body["id"]),
            type=JobType.ANALYZE,
            status=JobStatus.QUEUED,
        )
        session.add_all([delivery, job])
        session.commit()
        delivery_id = delivery.id
        job_id = job.id

    assert first_meeting.status_code == second_meeting.status_code == 201
    assert (
        first_meeting_body["participants"][0]["id"]
        != second_meeting_body["participants"][0]["id"]
    )
    assert client.get("/v1/meetings", headers=first_headers).json()["total"] == 1
    assert client.get(
        f"/v1/meetings/{second_meeting_body['id']}", headers=first_headers
    ).status_code == 404
    assert client.get(
        f"/v1/meetings/{first_meeting_body['id']}", headers=second_headers
    ).status_code == 404
    assert client.get(f"/v1/jobs/{job_id}", headers=second_headers).status_code == 404
    assert client.patch(
        f"/v1/meetings/{first_meeting_body['id']}/emails/{delivery_id}",
        headers=second_headers,
        json={"subject": "Changed by another account"},
    ).status_code == 404
    assert client.get(
        "/v1/meetings",
        headers={"X-API-Key": "test-key"},
    ).json()["total"] == 0


def test_auth_rejects_bad_credentials_and_unconfigured_legacy_signup(
    client: TestClient,
) -> None:
    login = client.post(
        "/v1/auth/login",
        json={"email": "unknown@example.com", "password": PASSWORD},
    )
    reserved_signup = client.post(
        "/v1/auth/signup",
        json={
            "name": "Legacy Owner",
            "email": "test-owner@example.com",
            "password": PASSWORD,
        },
    )

    assert login.status_code == 401
    assert reserved_signup.status_code == 409
    assert client.get("/v1/meetings").status_code == 401
