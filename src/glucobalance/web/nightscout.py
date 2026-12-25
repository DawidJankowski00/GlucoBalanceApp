"""The Nightscout-shaped addresses GlucoAssist sends to (ADR 0023).

There is no login cookie here: the ``api-secret`` header says whose readings these are. Errors
are JSON with the status codes a Nightscout server uses, because the phone shows them to the user.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError

from glucobalance.glucoassist_service import (
    Received,
    accepts,
    authenticate,
    delete_treatment,
    receive_entries,
    receive_treatments,
)
from glucobalance.models import CGMConnection
from glucobalance.push import deliver
from glucobalance.security import client_ip
from glucobalance.web.deps import DbSession

router = APIRouter(prefix="/api/v1")

# GlucoAssist sends at most 5000 readings of up to 350 bytes at once.
MAX_BODY_BYTES = 4 * 1024 * 1024


def _connection(request: Request, db: DbSession) -> CGMConnection:
    """Whose data this is. Wrong keys are counted per address, so they cannot be guessed."""
    limiter = request.app.state.ingest_limiter
    address = client_ip(request)
    if limiter.retry_after(address):
        raise HTTPException(429, "Too many wrong keys. Try again later.")
    connection = authenticate(db, request.headers.get("api-secret"))
    if connection is None:
        limiter.allow(address)
        raise HTTPException(401, "Unauthorized")
    if not accepts(connection):
        raise HTTPException(403, "Glucose monitoring is not set to CGM in GlucoBalanceApp.")
    return connection


Connection = Annotated[CGMConnection, Depends(_connection)]


async def _payload(request: Request, _connection: Connection) -> Any:
    """The JSON body, read only after the key was checked and only up to the size limit."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, "Too much data at once.")
    try:
        return json.loads(body)
    except ValueError:
        raise HTTPException(400, "The body is not JSON.") from None


Payload = Annotated[Any, Depends(_payload)]


def _receive(
    request: Request,
    db: DbSession,
    connection: CGMConnection,
    payload: Any,
    receive: Callable[..., Received],
) -> dict[str, int]:
    try:
        received = receive(db, connection, payload, now=datetime.now(UTC))
        db.commit()
    except IntegrityError:
        # The phone sent the same data twice at the same moment. It tries again by itself.
        db.rollback()
        raise HTTPException(503, "Busy with the same data. Try again.") from None
    if received.alert is not None:
        deliver(db, [received.alert], request.app.state.push_sender)
        db.commit()
    return {"status": 200, "added": received.added}


@router.get("/status")
@router.get("/status.json")
def status(request: Request, _connection: Connection) -> dict[str, object]:
    """Lets the user (or an app) check the address and the key."""
    return {"status": "ok", "name": request.app.state.settings.app_name, "apiEnabled": True}


@router.post("/entries")
@router.post("/entries.json")
def post_entries(
    request: Request, db: DbSession, connection: Connection, payload: Payload
) -> dict[str, int]:
    return _receive(request, db, connection, payload, receive_entries)


@router.put("/treatments")
@router.post("/treatments")
def put_treatments(
    request: Request, db: DbSession, connection: Connection, payload: Payload
) -> dict[str, int]:
    return _receive(request, db, connection, payload, receive_treatments)


@router.delete("/treatments/{external_id}")
def remove_treatment(db: DbSession, connection: Connection, external_id: str) -> dict[str, int]:
    """Always 200: the phone deletes an entry before it sends it, also one never sent before."""
    removed = delete_treatment(db, connection, external_id)
    db.commit()
    return {"status": 200, "n": removed}
