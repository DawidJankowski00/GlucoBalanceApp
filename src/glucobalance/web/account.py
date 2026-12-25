"""Account page: password, logged-in devices, data export (JSON or CSV) and deletion."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from glucobalance import data_export, login_sessions
from glucobalance.accounts import AccountError, change_password, verify_password
from glucobalance.demo_data import DEMO_EMAILS
from glucobalance.models import User
from glucobalance.web.deps import SESSION_LOGIN_KEY, CurrentUser, DbSession, Templates
from glucobalance.web.rendering import render

router = APIRouter()


TOO_MANY = "Too many attempts. Wait a few minutes and try again."


def _may_try_password(request: Request, user: User) -> bool:
    """Slow down guessing the password from a device that is already logged in."""
    allowed: bool = request.app.state.password_limiter.allow(str(user.id))
    return allowed


def _page(
    request: Request,
    templates: Templates,
    user: User,
    *,
    error: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return render(
        request,
        templates,
        "account.html",
        user,
        status_code=status_code,
        error=error,
        has_password=bool(user.password_hash),
    )


def _download(content: str | bytes, media_type: str, filename: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/account", response_class=HTMLResponse)
def account_page(request: Request, user: CurrentUser, templates: Templates) -> HTMLResponse:
    return _page(request, templates, user)


@router.post("/account/password", response_model=None)
def new_password(
    request: Request,
    user: CurrentUser,
    db: DbSession,
    templates: Templates,
    current_password: Annotated[str, Form()] = "",
    new_password: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Change the password and log out every other device."""
    if not _may_try_password(request, user):
        return _page(request, templates, user, error=TOO_MANY, status_code=429)
    try:
        change_password(db, user, current_password, new_password)
    except AccountError as error:
        return _page(request, templates, user, error=str(error), status_code=422)
    login_sessions.end_others(db, user, request.session.get(SESSION_LOGIN_KEY))
    db.commit()
    request.session["flash"] = "Password changed. Your other devices were logged out."
    return RedirectResponse("/account", status_code=303)


@router.post("/account/logout-others")
def log_out_others(request: Request, user: CurrentUser, db: DbSession) -> RedirectResponse:
    count = login_sessions.end_others(db, user, request.session.get(SESSION_LOGIN_KEY))
    db.commit()
    request.session["flash"] = f"Logged out {count} other device{'' if count == 1 else 's'}."
    return RedirectResponse("/account", status_code=303)


@router.get("/account/export.json")
def export_json(user: CurrentUser, db: DbSession) -> Response:
    data = data_export.collect(db, user, now=datetime.now(UTC))
    return _download(data_export.to_json(data), "application/json", "glucobalance-export.json")


@router.get("/account/export.zip")
def export_csv(user: CurrentUser, db: DbSession) -> Response:
    data = data_export.collect(db, user, now=datetime.now(UTC))
    return _download(data_export.to_csv_zip(data), "application/zip", "glucobalance-export.zip")


@router.post("/account/delete", response_model=None)
def delete_account(
    request: Request,
    user: CurrentUser,
    db: DbSession,
    templates: Templates,
    confirm_email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Delete after the user retypes their email (and password, where the account has one)."""
    if not _may_try_password(request, user):
        return _page(request, templates, user, error=TOO_MANY, status_code=429)
    problem = None
    if user.email in DEMO_EMAILS:
        problem = "The demo accounts are shared and cannot be deleted."
    elif confirm_email.strip().lower() != user.email:
        problem = "Type your email address exactly to confirm."
    elif user.password_hash and not verify_password(password, user.password_hash):
        problem = "The password is not right."
    if problem is not None:
        return _page(request, templates, user, error=problem, status_code=422)
    data_export.delete_account(db, user)
    db.commit()
    request.session.clear()
    request.session["flash"] = "Your account and all its data were deleted."
    return RedirectResponse("/login", status_code=303)
