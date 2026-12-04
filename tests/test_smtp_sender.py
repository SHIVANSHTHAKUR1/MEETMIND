"""SMTP sender adapter tests."""

from unittest.mock import MagicMock, patch

from meetmind.config import Settings
from meetmind.delivery.smtp import SmtpEmailSender, create_configured_email_sender


def test_smtp_sender_builds_multipart_message() -> None:
    client = MagicMock()
    client.__enter__.return_value = client
    with patch("meetmind.delivery.smtp.smtplib.SMTP", return_value=client) as smtp:
        SmtpEmailSender(
            host="localhost",
            port=1025,
            from_email="meetmind@example.test",
        ).send(
            recipient="person@example.test",
            subject="Follow-up",
            body_text="Plain body",
            body_html="<p>HTML body</p>",
        )

    smtp.assert_called_once_with("localhost", 1025, timeout=10.0)
    message = client.send_message.call_args.args[0]
    assert message["From"] == "meetmind@example.test"
    assert message["To"] == "person@example.test"
    assert message["Subject"] == "Follow-up"
    assert message.get_body(preferencelist=("plain",)).get_content() == "Plain body\n"
    assert message.get_body(preferencelist=("html",)).get_content() == "<p>HTML body</p>\n"


def test_smtp_sender_supports_starttls_and_authentication() -> None:
    client = MagicMock()
    client.__enter__.return_value = client
    with patch("meetmind.delivery.smtp.smtplib.SMTP", return_value=client):
        SmtpEmailSender(
            host="localhost",
            port=587,
            from_email="meetmind@example.test",
            username="user",
            password="secret",
            starttls=True,
        ).send(
            recipient="person@example.test",
            subject="Follow-up",
            body_text="Plain",
            body_html="<p>HTML</p>",
        )

    client.starttls.assert_called_once_with()
    client.login.assert_called_once_with("user", "secret")


def test_configured_sender_requires_explicit_non_dry_run_settings() -> None:
    assert create_configured_email_sender(Settings(_env_file=None)) is None
    settings = Settings(
        dry_run=False,
        enable_live_email_send=True,
        smtp_host="localhost",
        smtp_from_email="meetmind@example.test",
    )
    assert isinstance(create_configured_email_sender(settings), SmtpEmailSender)
