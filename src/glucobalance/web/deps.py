"""FastAPI dependencies shared by the routes."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from glucobalance import login_sessions
from glucobalance.foods import FoodSource
from glucobalance.models import User

SESSION_LOGIN_KEY = "login"


class LoginRequired(Exception):
    """Raised by ``current_user`` when nobody is logged in; the app turns it into a redirect."""


def login_required_handler(_request: Request, _exc: Exception) -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


def get_db(request: Request) -> Iterator[Session]:
    """One database session per request, closed afterwards. Routes commit explicitly."""
    with request.app.state.session_factory() as session:
        yield session


def get_templates(request: Request) -> Jinja2Templates:
    templates: Jinja2Templates = request.app.state.templates
    return templates


def get_food_source(request: Request) -> FoodSource:
    source: FoodSource = request.app.state.food_source
    return source


def current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User:
    now = datetime.now(UTC)
    login = login_sessions.find(db, request.session.get(SESSION_LOGIN_KEY), now=now)
    if login is None:
        request.session.clear()
        raise LoginRequired
    if now - login.last_seen_at > login_sessions.SEEN_EVERY:
        login.last_seen_at = now
        db.commit()
    return login.user


def log_in(request: Request, db: Session, user: User) -> RedirectResponse:
    """Start a fresh login for ``user`` on this device and go to the home page. Commits."""
    login_sessions.end(db, request.session.get(SESSION_LOGIN_KEY))
    request.session.clear()
    request.session[SESSION_LOGIN_KEY] = login_sessions.start(db, user, now=datetime.now(UTC))
    db.commit()
    return RedirectResponse("/", status_code=303)


DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(current_user)]
Templates = Annotated[Jinja2Templates, Depends(get_templates)]
FoodSources = Annotated[FoodSource, Depends(get_food_source)]
