"""Helpers for enforcing account ownership in service sessions."""

from uuid import UUID

from sqlalchemy.orm import Session

from meetmind.errors import UnauthorizedError


def account_id_for_session(session: Session) -> UUID:
    """Return the authenticated account id stored on the request session."""

    account_id = session.info.get("account_id")
    if not isinstance(account_id, UUID):
        raise UnauthorizedError("An authenticated account is required.")
    return account_id
