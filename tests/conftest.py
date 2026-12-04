"""Shared test fixtures."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from meetmind.config import get_settings
from meetmind.db.base import Base
from meetmind.db.models import Account
from meetmind.main import create_app

TEST_OWNER_EMAIL = "test-owner@example.com"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> TestClient:
    """Return a test client with deterministic development settings."""

    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("LEGACY_OWNER_EMAIL", TEST_OWNER_EMAIL)
    monkeypatch.setenv("AUTH_SECRET_KEY", "test-auth-secret-not-for-production-123456")
    for key in (
        "GMAIL_CLIENT_ID",
        "GMAIL_CLIENT_SECRET",
        "GMAIL_REFRESH_TOKEN",
        "GMAIL_FROM_EMAIL",
        "SMTP_HOST",
        "SMTP_FROM_EMAIL",
    ):
        monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()
    app = create_app()
    Base.metadata.create_all(app.state.session_factory.kw["bind"])
    with app.state.session_factory() as session:
        session.add(Account(email=TEST_OWNER_EMAIL, name="Test Owner"))
        session.commit()
    return TestClient(app)


@pytest.fixture
def session(client: TestClient) -> Session:
    """Return a transaction-scoped session for service tests."""

    session_factory = client.app.state.session_factory
    with session_factory() as session:
        account = session.scalar(
            select(Account).where(Account.email == TEST_OWNER_EMAIL)
        )
        assert account is not None
        session.info["account_id"] = account.id
        yield session
