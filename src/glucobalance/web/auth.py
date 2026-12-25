"""Sign-up, login and logout."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from glucobalance import login_sessions
from glucobalance.accounts import AccountError, authenticate, normalize_email, register
from glucobalance.security import client_ip
from glucobalance.web.deps import SESSION_LOGIN_KEY, DbSession, Templates, log_in
from glucobalance.web.rendering import render

router = APIRouter()


def _no_sign_up_in_the_demo(request: Request) -> None:
    """The public demo holds synthetic people only, so nobody can enter their own data there."""
    if request.app.state.settings.demo_mode:
        raise HTTPException(status_code=404)


def _too_many(request: Request, templates: Templates, template: str) -> HTMLResponse:
    return render(
        request,
        templates,
        template,
        status_code=429,
        error="Too many attempts. Wait a few minutes and try again.",
    )


@router.get("/signup", response_class=HTMLResponse)
def signup_form(request: Request, templates: Templates) -> HTMLResponse:
    _no_sign_up_in_the_demo(request)
    return render(request, templates, "auth/signup.html")


@router.post("/signup", response_model=None)
def signup(
    request: Request,
    db: DbSession,
    templates: Templates,
    email: Annotated[str, Form()],
    display_name: Annotated[str, Form()],
    password: Annotated[str, Form()],
) -> HTMLResponse | RedirectResponse:
    _no_sign_up_in_the_demo(request)
    if not request.app.state.signup_limiter.allow(client_ip(request)):
        return _too_many(request, templates, "auth/signup.html")
    try:
        user = register(db, email, display_name, password)
    except AccountError as error:
        return render(
            request,
            templates,
            "auth/signup.html",
            status_code=422,
            error=str(error),
            email=email,
            display_name=display_name,
        )
    return log_in(request, db, user)


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, templates: Templates) -> HTMLResponse:
    return render(request, templates, "auth/login.html")


@router.post("/login", response_model=None)
def login(
    request: Request,
    db: DbSession,
    templates: Templates,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
) -> HTMLResponse | RedirectResponse:
    ip_limiter = request.app.state.login_ip_limiter
    email_limiter = request.app.state.login_email_limiter
    email_key = normalize_email(email)
    # Check both before counting either, so a blocked caller does not keep the clock running.
    if ip_limiter.retry_after(client_ip(request)) or email_limiter.retry_after(email_key):
        return _too_many(request, templates, "auth/login.html")
    ip_limiter.allow(client_ip(request))
    email_limiter.allow(email_key)
    user = authenticate(db, email, password)
    if user is not None:
        email_limiter.reset(email_key)
    if user is None:
        return render(
            request,
            templates,
            "auth/login.html",
            status_code=401,
            error="Wrong email or password.",
            email=email,
        )
    return log_in(request, db, user)


@router.post("/logout")
def logout(request: Request, db: DbSession) -> RedirectResponse:
    login_sessions.end(db, request.session.get(SESSION_LOGIN_KEY))
    db.commit()
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
