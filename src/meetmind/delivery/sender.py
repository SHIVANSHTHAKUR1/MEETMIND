"""Provider-independent email sender contract."""

from typing import Protocol


class EmailSender(Protocol):
    """Capability required to send one email."""

    def send(
        self,
        *,
        recipient: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        """Send one email through an external provider."""
