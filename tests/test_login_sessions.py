"""Logins kept on the server: ending one really ends it, on this device or on the others."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from glucobalance import login_sessions
from glucobalance.accounts import register
from glucobalance.config import Settings
from glucobalance.main import create_app
from glucobalance.models import LoginSession
from test_web import PASSWORD, saved_user, sign_up

NOW = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)
NEW_PASSWORD = "another good one"


def test_only_a_hash_of_the_token_is_stored(session: Session) -> None:
    user = register(session, "ann@example.com", "Ann", PASSWORD)
    token = login_sessions.start(session, user, now=NOW)
    login = login_sessions.find(session, token, now=NOW)
    assert login is not None
    assert login.user == user
    assert token not in login.token_hash


@pytest.mark.parametrize("token", [None, 1, "", "made-up"])
def test_other_tokens_find_nothing(session: Session, token: object) -> None:
    assert login_sessions.find(session, token, now=NOW) is None


def test_a_login_expires_two_weeks_after_the_last_visit(session: Session) -> None:
    user = register(session, "ann@example.com", "Ann", PASSWORD)
    token = login_sessions.start(session, user, now=NOW)
    assert login_sessions.find(session, token, now=NOW + timedelta(days=14)) is not None
    late = NOW + timedelta(days=14, seconds=1)
    assert login_sessions.find(session, token, now=late) is None
    login_sessions.start(session, user, now=late)  # clears the expired one
    assert session.query(LoginSession).count() == 1


def cookie(client: TestClient) -> dict[str, str]:
    return {"cookie": f"session={client.cookies['session']}"}


def is_logged_in(client: TestClient, headers: dict[str, str]) -> bool:
    client.cookies.clear()
    response = client.get("/account", headers=headers, follow_redirects=False)
    return int(response.status_code) == 200


def test_a_copied_cookie_stops_working_after_logout(client: TestClient) -> None:
    sign_up(client)
    copied = cookie(client)
    assert client.get("/account", follow_redirects=False).status_code == 200
    client.post("/logout")
    assert not is_logged_in(client, copied)


def test_changing_the_password_logs_out_the_other_devices(client: TestClient) -> None:
    sign_up(client)
    other = cookie(client)
    client.cookies.clear()
    client.post("/login", data={"email": "ann@example.com", "password": PASSWORD})
    page = client.post(
        "/account/password", data={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert "Password changed" in page.text
    this = cookie(client)
    assert is_logged_in(client, this)
    assert not is_logged_in(client, other)
    old = client.post("/login", data={"email": "ann@example.com", "password": PASSWORD})
    assert old.status_code == 401


def test_logging_out_only_the_other_devices(client: TestClient) -> None:
    sign_up(client)
    other = cookie(client)
    client.cookies.clear()
    client.post("/login", data={"email": "ann@example.com", "password": PASSWORD})
    assert "Logged out 1 other device." in client.post("/account/logout-others").text
    assert client.get("/account", follow_redirects=False).status_code == 200
    assert not is_logged_in(client, other)


def test_a_wrong_current_password_is_refused_and_limited(client: TestClient) -> None:
    sign_up(client)
    data = {"current_password": "wrong password!", "new_password": NEW_PASSWORD}
    codes = [client.post("/account/password", data=data).status_code for _ in range(9)]
    assert codes == [422] * 8 + [429]


def test_the_last_visit_is_kept_by_the_hour(client: TestClient, engine: Engine) -> None:
    sign_up(client)
    session, _ = saved_user(engine)
    with session:
        login = session.query(LoginSession).one()
        long_ago = login.last_seen_at - timedelta(days=3)
        login.last_seen_at = long_ago
        session.commit()
        client.get("/account")
        session.refresh(login)
        assert login.last_seen_at > long_ago


def test_the_forwarded_address_is_counted_from_the_end(engine: Engine) -> None:
    """A caller can put anything at the start of X-Forwarded-For; the proxy adds to the end."""
    settings = Settings(environment="test", secret_key="k", trust_proxy=True)
    data = {"email": "x", "display_name": "x", "password": "x"}
    with TestClient(create_app(settings, engine)) as client:
        codes = [
            client.post(
                "/signup", data=data, headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.7"}
            ).status_code
            for i in range(11)
        ]
    assert codes == [422] * 10 + [429]
