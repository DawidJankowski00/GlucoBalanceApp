"""GlucoAssist: the phone app sends its readings and journal here (ADR 0023).

LibreLinkUp is polled; GlucoAssist pushes. It speaks the Nightscout protocol, so the user turns
on "Send to Nightscout" in GlucoAssist and enters this server's address and a key made here.

The key is random and shown once. Nightscout clients send the SHA-1 of the key, and only the
SHA-256 of that is stored, so a copy of the database does not let anyone send readings. SHA-1
is the protocol's choice; it is safe here because the key is random, not a chosen password.

Like the other services, functions take ``now``, flush and never commit.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from glucobalance.cgm.alerts import is_stale
from glucobalance.cgm.nightscout import Treatment, parse_entries, parse_treatments
from glucobalance.cgm_service import (
    CGMSettingsError,
    check_alert,
    get_connection,
    prepare_connection,
    store_readings,
)
from glucobalance.entries import MAX_AGE
from glucobalance.features import feature_flags
from glucobalance.models import (
    CarbEntry,
    CGMConnection,
    CGMSourceKind,
    DoseKind,
    InsulinDose,
    InsulinType,
    Notification,
    User,
)
from glucobalance.repositories import CarbRepository, GlucoseRepository, InsulinRepository
from glucobalance.treatment_service import DUPLICATE_WINDOW

_SHA1_HEX = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True, slots=True)
class Received:
    """What came of one message."""

    added: int
    alert: Notification | None = None


def _stored(api_secret: str) -> str:
    return hashlib.sha256(api_secret.encode()).hexdigest()


def is_connected(connection: CGMConnection | None) -> bool:
    return (
        connection is not None
        and connection.enabled
        and connection.source is CGMSourceKind.GLUCOASSIST
    )


def connect(session: Session, user: User) -> str:
    """Make GlucoAssist the CGM source and return its new key. An old key stops working.

    GlucoAssist first sends its last 30 days. What another source already imported is not taken
    again: only readings after the newest one stored so far.
    """
    settings = user.settings
    if (
        settings is None
        or not feature_flags(settings.delivery_mode, settings.monitoring_mode).cgm_import
    ):
        raise CGMSettingsError("Switch glucose monitoring to CGM in Settings first.")
    newest = GlucoseRepository(session).latest_sensor(user.id)
    was_connected = is_connected(get_connection(session, user))
    connection = prepare_connection(session, user, CGMSourceKind.GLUCOASSIST)
    if not was_connected:
        connection.import_from = newest.measured_at if newest else None
    key = secrets.token_urlsafe(24)
    connection.ingest_key_hash = _stored(hashlib.sha1(key.encode()).hexdigest())
    session.flush()
    return key


def disconnect(session: Session, user: User) -> None:
    """Stop accepting readings. What was imported stays."""
    connection = get_connection(session, user)
    if connection is not None and connection.source is CGMSourceKind.GLUCOASSIST:
        connection.enabled = False
        connection.ingest_key_hash = None
        connection.alert_kind = None
        connection.alert_sent_at = None
        session.flush()


def authenticate(session: Session, api_secret: str | None) -> CGMConnection | None:
    """The connection whose key this ``api-secret`` header is the SHA-1 of."""
    sent = (api_secret or "").strip().lower()
    if not _SHA1_HEX.fullmatch(sent):
        return None
    connection = session.scalars(
        select(CGMConnection).where(CGMConnection.ingest_key_hash == _stored(sent))
    ).one_or_none()
    return connection if is_connected(connection) else None


def accepts(connection: CGMConnection) -> bool:
    """False after the user switched to a glucometer: then no CGM data is wanted."""
    settings = connection.user.settings
    return (
        settings is not None
        and feature_flags(settings.delivery_mode, settings.monitoring_mode).cgm_import
    )


def receive_entries(
    session: Session, connection: CGMConnection, payload: Any, *, now: datetime
) -> Received:
    """Store the new readings in ``payload`` and raise a live alert if one is due.

    Sending the same readings again adds nothing. A backlog of old values never alerts: only a
    fresh newest reading does. Missing readings are noticed by the scheduler, as for LibreLinkUp.
    """
    readings = parse_entries(payload, now=now)
    if connection.import_from is not None:
        readings = [r for r in readings if r.measured_at > connection.import_from]
    added = store_readings(session, connection, readings)
    connection.last_poll_at = now
    connection.last_success_at = now
    connection.last_error = None
    session.flush()
    settings = connection.user.settings
    if not added or settings is None or is_stale(connection.last_reading_at, now):
        return Received(added)
    return Received(added, check_alert(session, connection, settings, now=now))


def _already_logged(session: Session, user_id: int, item: Treatment) -> bool:
    """Did the user log the same dose or meal here by hand at almost the same time?

    Counting it twice would double the insulin on board, so the copy from the phone is left out.
    """
    start = item.at - DUPLICATE_WINDOW
    end = item.at + DUPLICATE_WINDOW + timedelta(microseconds=1)
    if item.units is not None:
        return any(
            dose.external_id is None
            and dose.units == item.units
            and dose.insulin_type is item.insulin_type
            for dose in InsulinRepository(session).between(user_id, start, end)
        )
    return any(
        entry.external_id is None and entry.grams == item.carbs_g
        for entry in CarbRepository(session).between(user_id, start, end)
    )


def delete_treatment(session: Session, connection: CGMConnection, external_id: str) -> int:
    """Remove an imported dose or meal. Entries logged here by hand are never touched."""
    removed = 0
    for model in (InsulinDose, CarbEntry):
        rows = session.scalars(
            select(model.id).where(
                model.user_id == connection.user_id, model.external_id == external_id
            )
        ).all()
        if rows:
            session.execute(delete(model).where(model.id.in_(rows)))
            removed += len(rows)
    return removed


def receive_treatments(
    session: Session, connection: CGMConnection, payload: Any, *, now: datetime
) -> Received:
    """Store insulin and carbs from the journal. An entry sent again replaces its old version.

    They are records of what was taken, so they are kept even above the user's max bolus: insulin
    on board must know about them. A time slightly ahead counts as now, as in ``log_dose``.
    """
    user_id = connection.user_id
    added = 0
    for item in parse_treatments(payload, now=now, max_age=MAX_AGE):
        delete_treatment(session, connection, item.external_id)
        if _already_logged(session, user_id, item):
            continue
        at = min(item.at, now)
        if item.units is not None:
            long_acting = item.insulin_type is InsulinType.LONG
            session.add(
                InsulinDose(
                    user_id=user_id,
                    taken_at=at,
                    units=item.units,
                    insulin_type=item.insulin_type,
                    kind=DoseKind.BASAL if long_acting else DoseKind.BOLUS,
                    external_id=item.external_id,
                )
            )
        else:
            session.add(
                CarbEntry(
                    user_id=user_id, eaten_at=at, grams=item.carbs_g, external_id=item.external_id
                )
            )
        session.flush()
        added += 1
    connection.last_poll_at = now
    session.flush()
    return Received(added)
