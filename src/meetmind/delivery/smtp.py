"""SMTP email sender adapter."""

import smtplib
from email.message import EmailMessage

from meetmind.config import Settings
from meetmind.delivery.sender import EmailSender


class SmtpEmailSender:
    """Send multipart email through an SMTP server."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        from_email: str,
        username: str | None = None,
        password: str | None = None,
        starttls: bool = False,
        timeout_sec: float = 10.0,
    ) -> None:
        self._host = host
        self._port = port
        self._from_email = from_email
        self._username = username
        self._password = password
        self._starttls = starttls
        self._timeout_sec = timeout_sec

    def send(
        self,
        *,
        recipient: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        """Send one plain-text and HTML email through SMTP."""

        message = EmailMessage()
        message["From"] = self._from_email
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body_text)
        message.add_alternative(body_html, subtype="html")
        with smtplib.SMTP(
            self._host,
            self._port,
            timeout=self._timeout_sec,
        ) as client:
            if self._starttls:
                client.starttls()
            if self._username is not None:
                if self._password is None:
                    raise ValueError("smtp_password is required with smtp_username.")
                client.login(self._username, self._password)
            client.send_message(message)


def create_configured_email_sender(settings: Settings) -> EmailSender | None:
    """Create SMTP delivery only when explicitly configured and not in dry-run mode."""

    if (
        settings.dry_run
        or not settings.enable_live_email_send
        or settings.smtp_host is None
        or settings.smtp_from_email is None
    ):
        return None
    return SmtpEmailSender(
        host=settings.smtp_host,
        port=settings.smtp_port,
        from_email=settings.smtp_from_email,
        username=settings.smtp_username,
        password=settings.smtp_password,
        starttls=settings.smtp_starttls,
        timeout_sec=settings.smtp_timeout_sec,
    )
