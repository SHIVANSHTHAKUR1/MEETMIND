"""FastAPI dependencies for configuration and authentication."""

from __future__ import annotations

import hmac
from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.config import Settings, get_settings
from meetmind.db.models import Account
from meetmind.errors import UnauthorizedError
from meetmind.services.auth import account_from_token
from meetmind.services.meetings import normalize_email

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_app_settings() -> Settings:
    """Return application settings through a dependency-friendly function."""

    return get_settings()


def require_authenticated_account(
    request: Request,
    session: SessionDependency,
    api_key: Annotated[str | None, Depends(api_key_header)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Authenticate a browser account or trusted server API client."""

    settings: Settings = request.app.state.settings
    account: Account | None
    if authorization is not None:
        scheme, separator, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not token:
            raise UnauthorizedError("Missing or invalid bearer token.")
        account = account_from_token(session, token, settings)
    elif api_key is not None:
        if not hmac.compare_digest(
            api_key.encode("utf-8"), settings.api_key.encode("utf-8")
        ):
            raise UnauthorizedError("Missing or invalid API key.")
        if settings.legacy_owner_email is None:
            raise UnauthorizedError("The trusted API account is not configured.")
        account = session.scalar(
            select(Account).where(
                Account.email == normalize_email(settings.legacy_owner_email)
            )
        )
        if account is None:
            raise UnauthorizedError("The trusted API account is not provisioned.")
    else:
        raise UnauthorizedError("A bearer token or API key is required.")
    session.info["account_id"] = account.id


def get_session(request: Request) -> Generator[Session, None, None]:
    """Yield a request-scoped database session."""

    factory = request.app.state.session_factory
    with factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


SessionDependency = Annotated[Session, Depends(get_session)]
