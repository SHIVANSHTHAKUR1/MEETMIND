"""Tests for local activation of the legacy owner account."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from meetmind import auth_cli
from meetmind.db.models import Account
from meetmind.services.auth import verify_password


def test_owner_activation_hashes_the_locally_prompted_password(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Activate the configured owner without printing or storing its password."""

    password = "local-test-password-2026!"
    monkeypatch.setattr(auth_cli, "getpass", lambda prompt: password)

    auth_cli.activate_owner_account()

    with client.app.state.session_factory() as session:
        account = session.scalar(
            select(Account).where(Account.email == "test-owner@example.com")
        )
        assert account is not None
        assert account.password_hash != password
        assert verify_password(password, account.password_hash)
    assert password not in capsys.readouterr().out
