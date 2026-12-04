"""Account credentials and short-lived bearer-token services."""

import base64
import hashlib
import hmac
import json
import secrets
import time
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.api.schemas.auth import AuthAccountResponse, AuthResponse
from meetmind.config import Settings
from meetmind.db.models import Account
from meetmind.errors import ConflictError, ServiceUnavailableError, UnauthorizedError
from meetmind.services.meetings import normalize_email

_PASSWORD_ITERATIONS = 600_000
_PASSWORD_MIN_LENGTH = 12


def hash_password(password: str) -> str:
    """Hash a password with a per-password salt and PBKDF2-SHA256."""

    if len(password) < _PASSWORD_MIN_LENGTH or len(password) > 256:
        raise ValueError("Password must contain 12 to 256 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${_PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Check a password against the stored PBKDF2 hash."""

    if stored_hash is None:
        return False
    try:
        scheme, iterations, salt_hex, digest_hex = stored_hash.split("$", maxsplit=3)
        if scheme != "pbkdf2_sha256":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def register_account(
    session: Session,
    *,
    name: str,
    email: str,
    password: str,
    settings: Settings,
) -> AuthResponse:
    """Register a new account and return an access token."""

    normalized_email = normalize_email(email)
    if (
        settings.legacy_owner_email
        and normalized_email == normalize_email(settings.legacy_owner_email)
    ):
        raise ConflictError(
            "This account is reserved for local setup. Run the owner setup command."
        )
    existing = session.scalar(select(Account).where(Account.email == normalized_email))
    if existing is not None:
        if existing.password_hash is None:
            raise ConflictError(
                "This account is reserved for local setup. Run the owner setup command."
            )
        raise ConflictError("An account with this email already exists.")

    account = Account(
        name=name.strip(),
        email=normalized_email,
        password_hash=hash_password(password),
    )
    session.add(account)
    session.flush()
    return build_auth_response(account, settings)


def authenticate_account(
    session: Session, *, email: str, password: str, settings: Settings
) -> AuthResponse:
    """Validate account credentials and return an access token."""

    account = session.scalar(
        select(Account).where(Account.email == normalize_email(email))
    )
    if account is None or not verify_password(password, account.password_hash):
        raise UnauthorizedError("Invalid email or password.")
    return build_auth_response(account, settings)


def account_from_token(session: Session, token: str, settings: Settings) -> Account:
    """Resolve a signed, unexpired bearer token to its account."""

    try:
        encoded_payload, encoded_signature = token.split(".", maxsplit=1)
        signing_input = encoded_payload.encode()
        signature = _decode_urlsafe(encoded_signature)
        expected = hmac.new(_auth_secret(settings), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid token signature.")
        payload = json.loads(_decode_urlsafe(encoded_payload))
        account_id = UUID(payload["sub"])
        if int(payload["exp"]) <= int(time.time()):
            raise ValueError("Expired token.")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise UnauthorizedError("Invalid or expired access token.") from None

    account = session.get(Account, account_id)
    if account is None:
        raise UnauthorizedError("Invalid or expired access token.")
    return account


def build_auth_response(account: Account, settings: Settings) -> AuthResponse:
    """Create an account response and signed short-lived access token."""

    expires_in = settings.auth_token_ttl_seconds
    payload = json.dumps(
        {"sub": str(account.id), "exp": int(time.time()) + expires_in},
        separators=(",", ":"),
    ).encode()
    encoded_payload = _encode_urlsafe(payload)
    signature = hmac.new(
        _auth_secret(settings), encoded_payload.encode(), hashlib.sha256
    ).digest()
    return AuthResponse(
        access_token=f"{encoded_payload}.{_encode_urlsafe(signature)}",
        expires_in=expires_in,
        account=AuthAccountResponse(
            id=account.id,
            name=account.name or account.email.partition("@")[0],
            email=account.email,
        ),
    )


def _auth_secret(settings: Settings) -> bytes:
    """Return a signing key without exposing a production default."""

    secret = (
        settings.auth_secret_key.get_secret_value()
        if settings.auth_secret_key is not None
        else ""
    )
    if not secret.strip():
        if settings.environment == "development":
            secret = settings.api_key
        else:
            raise ServiceUnavailableError(
                "AUTH_SECRET_KEY must be configured for authentication."
            )
    if settings.environment != "development" and len(secret) < 32:
        raise ServiceUnavailableError("AUTH_SECRET_KEY must contain at least 32 characters.")
    return secret.encode()


def _encode_urlsafe(value: bytes) -> str:
    """Encode bytes as unpadded URL-safe base64."""

    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _decode_urlsafe(value: str) -> bytes:
    """Decode unpadded URL-safe base64."""

    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
