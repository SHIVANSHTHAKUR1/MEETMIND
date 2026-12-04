"""Gmail API email sender adapter."""

import base64
import json
import logging
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from email.message import EmailMessage
from urllib.error import HTTPError

from meetmind.config import Settings
from meetmind.delivery.sender import EmailSender
from meetmind.errors import EmailProviderError

GmailPost = Callable[[str, dict[str, str], bytes, float], bytes]
_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
logger = logging.getLogger(__name__)


class GmailApiEmailSender:
    """Send approved email through Gmail API using a stored OAuth refresh token."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        from_email: str,
        timeout_sec: float = 10.0,
        http_post: GmailPost | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._from_email = from_email
        self._timeout_sec = timeout_sec
        self._http_post = http_post or _http_post

    def send(
        self,
        *,
        recipient: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        """Send one multipart email using Gmail's users.messages.send endpoint."""

        access_token = self._access_token()
        message = EmailMessage()
        message["From"] = self._from_email
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body_text)
        message.add_alternative(body_html, subtype="html")
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")
        payload = json.dumps({"raw": raw}).encode("utf-8")
        self._http_post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            {
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            payload,
            self._timeout_sec,
        )

    def _access_token(self) -> str:
        response = self._http_post(
            _OAUTH_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded"},
            urllib.parse.urlencode(
                {
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                }
            ).encode("ascii"),
            self._timeout_sec,
        )
        token = json.loads(response).get("access_token")
        if not isinstance(token, str) or not token:
            raise ValueError("Gmail OAuth response did not contain an access token.")
        return token


def _provider_error_code(body: bytes) -> str | None:
    """Extract a safe provider error identifier without exposing its response body."""

    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    code: object
    if isinstance(error, str):
        code = error
    elif isinstance(error, dict):
        code = error.get("status")
    else:
        code = None
    if not isinstance(code, str) or re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", code) is None:
        return None
    return code


def _http_post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> bytes:
    """POST bytes and return the response body."""

    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except HTTPError as exc:
        error_code = _provider_error_code(exc.read(4096))
        stage = "OAuth token refresh" if url == _OAUTH_TOKEN_URL else "message submission"
        detail = f"HTTP {exc.code}"
        if error_code:
            detail += f": {error_code}"
        if stage == "OAuth token refresh":
            guidance = (
                "Verify the refresh token is active and belongs to the configured OAuth client."
            )
        else:
            guidance = "Verify the Gmail API authorization and token send scope."
        message = f"Gmail {stage} failed ({detail}). {guidance}"
        logger.warning("%s", message)
        raise EmailProviderError(message) from exc
    if not isinstance(payload, bytes):
        raise TypeError("Gmail HTTP response must be bytes.")
    return payload


def create_configured_gmail_sender(settings: Settings) -> EmailSender | None:
    """Create Gmail delivery only when all OAuth settings are explicitly configured."""

    if settings.dry_run or not settings.enable_live_email_send:
        return None
    client_id = settings.gmail_client_id
    client_secret = settings.gmail_client_secret
    refresh_token = settings.gmail_refresh_token
    from_email = settings.gmail_from_email
    if client_id is None or client_secret is None:
        return None
    if refresh_token is None or from_email is None:
        return None
    return GmailApiEmailSender(
        client_id=client_id,
        client_secret=client_secret,
        refresh_token=refresh_token,
        from_email=from_email,
        timeout_sec=settings.gmail_timeout_sec,
    )
