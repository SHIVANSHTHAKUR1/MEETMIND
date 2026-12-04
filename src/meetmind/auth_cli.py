"""Local-only commands for activating the pre-provisioned owner account."""

from getpass import getpass

from sqlalchemy import select

from meetmind.config import get_settings
from meetmind.db.models import Account
from meetmind.db.session import create_session_factory
from meetmind.services.auth import hash_password
from meetmind.services.meetings import normalize_email


def activate_owner_account() -> None:
    """Set a password for the configured legacy owner using local prompts."""

    settings = get_settings()
    if not settings.legacy_owner_email:
        raise RuntimeError("Set LEGACY_OWNER_EMAIL in the local environment first.")
    session_factory = create_session_factory(settings.database_url)
    with session_factory() as session:
        account = session.scalar(
            select(Account).where(
                Account.email == normalize_email(settings.legacy_owner_email)
            )
        )
        if account is None:
            raise RuntimeError(
                "The owner account is missing; apply database migrations first."
            )
        if account.password_hash is not None:
            raise RuntimeError("The owner account has already been activated.")
        password = getpass("New owner password (12+ characters): ")
        confirmation = getpass("Confirm new owner password: ")
        if password != confirmation:
            raise ValueError("The passwords did not match.")
        account.password_hash = hash_password(password)
        session.commit()
    print("Owner account activated.")


def main() -> None:
    """Run the local owner-account activation command."""

    try:
        activate_owner_account()
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
