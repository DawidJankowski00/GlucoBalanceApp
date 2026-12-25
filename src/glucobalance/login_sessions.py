"""Login sessions kept on the server (ADR 0022).

The cookie is signed but the browser owns it, so clearing it on logout does not stop a copy of
it. Here the cookie only carries a random token and the server decides whether it still counts:
logging out, changing the password or deleting the account ends it everywhere at once.

Functions take ``now`` and flush; the caller commits.
"""

import hashlib
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from glucobalance.models import LoginSession, User

LIFETIME = timedelta(days=14)  # since the last visit
# How exactly the last visit is kept: not a write on every page.
SEEN_EVERY = timedelta(hours=1)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start(session: Session, user: User, *, now: datetime) -> str:
    """Log ``user`` in and return the token for the cookie. Clears the user's expired logins."""
    session.execute(
        delete(LoginSession).where(
            LoginSession.user_id == user.id, LoginSession.last_seen_at < now - LIFETIME
        )
    )
    token = secrets.token_urlsafe(32)
    session.add(
        LoginSession(user_id=user.id, token_hash=_hash(token), created_at=now, last_seen_at=now)
    )
    session.flush()
    return token


def find(session: Session, token: object, *, now: datetime) -> LoginSession | None:
    """The login this cookie token stands for, or None when it has ended or expired."""
    if not isinstance(token, str):
        return None
    login = session.scalars(
        select(LoginSession).where(LoginSession.token_hash == _hash(token))
    ).one_or_none()
    if login is None or now - login.last_seen_at > LIFETIME:
        return None
    return login


def end(session: Session, token: object) -> None:
    """Log out the device that holds ``token``."""
    if isinstance(token, str):
        session.execute(delete(LoginSession).where(LoginSession.token_hash == _hash(token)))


def end_others(session: Session, user: User, token: object) -> int:
    """Log out every other device of ``user``; returns how many."""
    keep = _hash(token) if isinstance(token, str) else ""
    others = session.scalars(
        select(LoginSession).where(LoginSession.user_id == user.id, LoginSession.token_hash != keep)
    ).all()
    for login in others:
        session.delete(login)
    session.flush()
    return len(others)
