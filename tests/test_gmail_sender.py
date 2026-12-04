"""Gmail API sender adapter tests."""

import base64
import json
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from meetmind.config import Settings
from meetmind.delivery.gmail import GmailApiEmailSender, create_configured_gmail_sender
from meetmind.errors import EmailProviderError


def test_gmail_sender_refreshes_token_and_sends_multipart_message() -> None:
    calls: list[tuple[str, dict[str, str], bytes, float]] = []

    def fake_post(
        url: str, headers: dict[str, str], body: bytes, timeout: float
    ) -> bytes:
        calls.append((url, headers, body, timeout))
        if url.endswith("/token"):
            return b'{"access_token":"access-token"}'
        return b'{"id":"gmail-message-id"}'

    GmailApiEmailSender(
        client_id="client",
        client_secret="secret",
        refresh_token="refresh",
        from_email="meetmind@example.test",
        http_post=fake_post,
    ).send(
        recipient="person@example.test",
        subject="Follow-up",
        body_text="Plain body",
        body_html="<p>HTML body</p>",
    )

    assert len(calls) == 2
    token_url, _, token_body, _ = calls[0]
    assert token_url.endswith("/token")
    assert b"grant_type=refresh_token" in token_body
    send_url, send_headers, send_body, _ = calls[1]
    assert send_url.endswith("/users/me/messages/send")
    assert send_headers["Authorization"] == "Bearer access-token"
    raw = json.loads(send_body)["raw"]
    padding = "=" * (-len(raw) % 4)
    message = base64.urlsafe_b64decode(raw + padding).decode("utf-8")
    assert "To: person@example.test" in message
    assert "Subject: Follow-up" in message
    assert "Plain body" in message


def test_gmail_sender_requires_complete_non_dry_run_configuration() -> None:
    assert create_configured_gmail_sender(Settings(dry_run=True)) is None
    settings = Settings(
        dry_run=False,
        enable_live_email_send=True,
        gmail_client_id="client",
        gmail_client_secret="secret",
        gmail_refresh_token="refresh",
        gmail_from_email="meetmind@example.test",
    )
    assert isinstance(create_configured_gmail_sender(settings), GmailApiEmailSender)


def test_gmail_oauth_error_is_sanitized_and_actionable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider_error = HTTPError(
        "https://oauth2.googleapis.com/token",
        400,
        "Bad Request",
        hdrs=None,
        fp=BytesIO(
            b'{"error":"invalid_grant","error_description":"do not expose this detail"}'
        ),
    )
    sender = GmailApiEmailSender(
        client_id="client",
        client_secret="secret",
        refresh_token="refresh",
        from_email="meetmind@example.test",
    )

    with patch(
        "meetmind.delivery.gmail.urllib.request.urlopen",
        side_effect=provider_error,
    ):
        with pytest.raises(EmailProviderError, match="HTTP 400.*invalid_grant") as exc:
            sender.send(
                recipient="person@example.test",
                subject="Follow-up",
                body_text="Plain body",
                body_html="<p>HTML body</p>",
            )

    assert "do not expose this detail" not in str(exc.value)
    assert "invalid_grant" in caplog.text
    assert "do not expose this detail" not in caplog.text
