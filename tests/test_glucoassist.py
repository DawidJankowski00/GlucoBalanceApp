"""GlucoAssist from end to end: connect on the settings page, then send as the phone does."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from glucobalance.config import Settings
from glucobalance.db import make_session_factory
from glucobalance.iob import insulin_on_board
from glucobalance.main import create_app
from glucobalance.models import (
    CarbEntry,
    CGMConnection,
    CGMSourceKind,
    DoseKind,
    GlucoseReading,
    InsulinDose,
    InsulinType,
    Notification,
    ReadingSource,
    User,
)
from glucobalance.push import PushPayload, PushTarget, subscribe
from glucobalance.repositories import GlucoseRepository
from glucobalance.scheduler import run_cgm_tick
from glucobalance.web.nightscout import MAX_BODY_BYTES
from test_nightscout import ms
from test_web import STEP1, onboard, saved_user, sign_up


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def entries(*values: int, newest: datetime | None = None, step: int = 1) -> list[dict[str, Any]]:
    """Readings every ``step`` minutes, oldest first, the last one at ``newest``."""
    last = newest or now()
    return [
        {
            "type": "sgv",
            "device": "3MH00TESTXX",
            "date": ms(last - timedelta(minutes=step * (len(values) - 1 - i))),
            "sgv": value,
            "direction": "Flat",
        }
        for i, value in enumerate(values)
    ]


def journal(entry_id: str = "ba0e1bbbbbbbbbbbbbbbbbbb", **values: object) -> dict[str, Any]:
    return {
        "_id": entry_id,
        "date": ms(now() - timedelta(minutes=5)),
        "enteredBy": "Juggluco",
        "carbs": None,
        "insulin": None,
        **values,
    }


def api_secret(key: str) -> dict[str, str]:
    """The header a Nightscout client sends: the SHA-1 of the secret."""
    return {"api-secret": hashlib.sha1(key.encode()).hexdigest()}


def connect(client: TestClient) -> dict[str, str]:
    """Press the button on the settings page and return the phone's headers."""
    page = client.post("/settings/cgm/glucoassist")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    found = re.search(r"API secret</dt><dd><code[^>]*>([^<]+)</code>", page.text)
    assert found
    return api_secret(found.group(1))


@pytest.fixture
def phone(client: TestClient) -> dict[str, str]:
    """Headers of a phone connected to a pump user with a CGM."""
    sign_up(client)
    onboard(client, STEP1)
    return connect(client)


def rows[M](engine: Engine, model: type[M]) -> list[M]:
    with make_session_factory(engine)() as session:
        return session.query(model).order_by("id").all()


# ---------- connecting ----------


def test_the_key_is_shown_once_and_only_a_hash_is_stored(
    client: TestClient, engine: Engine
) -> None:
    sign_up(client)
    onboard(client)
    page = client.post("/settings/cgm/glucoassist").text
    found = re.search(r"API secret</dt><dd><code[^>]*>([^<]+)</code>", page)
    assert found
    key = found.group(1)
    assert "http://testserver" in page
    assert key not in client.get("/settings/cgm").text
    assert "Connected." in client.get("/settings/cgm").text

    [connection] = rows(engine, CGMConnection)
    assert connection.source is CGMSourceKind.GLUCOASSIST
    assert connection.ingest_key_hash not in (None, key, api_secret(key)["api-secret"])
    export = client.get("/account/export.json").text
    assert connection.ingest_key_hash is not None
    assert connection.ingest_key_hash not in export


def test_a_glucometer_user_is_told_to_switch_first(client: TestClient) -> None:
    sign_up(client)
    onboard(client, {**STEP1, "monitoring_mode": "glucometer"})
    response = client.post("/settings/cgm/glucoassist")
    assert response.status_code == 422
    assert "Switch glucose monitoring to CGM" in response.text


def test_a_new_key_replaces_the_old_one(client: TestClient, phone: dict[str, str]) -> None:
    new = connect(client)
    assert client.get("/api/v1/status.json", headers=phone).status_code == 401
    assert client.get("/api/v1/status.json", headers=new).json()["status"] == "ok"


def test_disconnecting_refuses_the_phone_and_keeps_the_readings(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    client.post("/api/v1/entries", headers=phone, json=entries(120))
    client.post("/settings/cgm/glucoassist/disconnect")
    assert client.post("/api/v1/entries", headers=phone, json=entries(121)).status_code == 401
    assert len(rows(engine, GlucoseReading)) == 1


def test_switching_to_the_simulator_refuses_the_phone(
    client: TestClient, phone: dict[str, str]
) -> None:
    client.post("/settings/cgm/simulator", data={"enabled": "on"})
    assert client.post("/api/v1/entries", headers=phone, json=entries(120)).status_code == 401


def test_saving_librelinkup_switched_off_keeps_glucoassist(
    client: TestClient, phone: dict[str, str]
) -> None:
    response = client.post("/settings/cgm", data={"email": "", "server": "io"})
    assert response.status_code == 422
    assert client.get("/api/v1/status", headers=phone).status_code == 200


# ---------- who may send ----------


@pytest.mark.parametrize("header", [{}, {"api-secret": "x"}, {"api-secret": "a" * 40}])
def test_a_wrong_key_is_refused(
    client: TestClient, engine: Engine, phone: dict[str, str], header: dict[str, str]
) -> None:
    client.cookies.clear()
    assert client.post("/api/v1/entries", headers=header, json=entries(120)).status_code == 401
    assert rows(engine, GlucoseReading) == []


def test_the_login_cookie_is_not_a_key(client: TestClient, phone: dict[str, str]) -> None:
    assert client.post("/api/v1/entries", json=entries(120)).status_code == 401


def test_guessing_keys_is_slowed_down(client: TestClient, phone: dict[str, str]) -> None:
    codes = [
        client.get("/api/v1/status", headers=api_secret(str(i))).status_code for i in range(21)
    ]
    assert codes == [401] * 20 + [429]


def test_a_user_who_switched_to_a_glucometer_gets_nothing(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    session, user = saved_user(engine)
    with session:
        assert user.settings is not None
        user.settings.monitoring_mode = user.settings.monitoring_mode.GLUCOMETER
        session.commit()
    assert client.post("/api/v1/entries", headers=phone, json=entries(120)).status_code == 403


def test_each_phone_writes_only_to_its_own_user(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    client.post("/logout")
    sign_up(client, "bob@example.com")
    onboard(client)
    bob = connect(client)
    client.post("/api/v1/entries", headers=phone, json=entries(111))
    client.post("/api/v1/entries", headers=bob, json=entries(222))
    client.put("/api/v1/treatments", headers=phone, json=journal(insulin=4))
    client.delete("/api/v1/treatments/ba0e1bbbbbbbbbbbbbbbbbbb", headers=bob)
    ann_id, bob_id = (u.id for u in rows(engine, User))
    assert {(r.user_id, r.value_mgdl) for r in rows(engine, GlucoseReading)} == {
        (ann_id, 111),
        (bob_id, 222),
    }
    assert [d.user_id for d in rows(engine, InsulinDose)] == [ann_id]


# ---------- readings ----------


def test_readings_reach_the_live_page(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    response = client.post("/api/v1/entries", headers=phone, json=entries(118, 120, 122))
    assert response.status_code == 200  # GlucoAssist takes nothing else as success
    assert response.json() == {"status": 200, "added": 3}
    stored = rows(engine, GlucoseReading)
    assert [r.value_mgdl for r in stored] == [118, 120, 122]
    assert {r.source for r in stored} == {ReadingSource.GLUCOASSIST}
    page = client.get("/live").text
    assert "122 mg/dL" in page
    assert "steady" in page


def test_the_exact_bytes_of_the_phone_are_understood(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    """The text as the C++ code prints it (uploader.cpp), not as Python would write it."""
    at = now()
    body = (
        '[{"type":"sgv","device":"3MH00TESTXX","dateString":"2026-12-25T01:00:00.000+0100",'
        f'"date":{ms(at)},"sgv":97,"delta":-6.250,"direction":"FortyFiveDown","noise":1,'
        '"filtered":97000,"unfiltered":97000,"rssi":100}]'
    )
    headers = {**phone, "Content-Type": "application/json"}
    assert client.post("/api/v1/entries", headers=headers, content=body).status_code == 200
    [reading] = rows(engine, GlucoseReading)
    assert (reading.value_mgdl, reading.measured_at) == (97, at)


def test_sending_again_adds_nothing(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    message = entries(118, 120)
    client.post("/api/v1/entries", headers=phone, json=message)
    again = client.post("/api/v1/entries", headers=phone, json=message)
    assert again.json()["added"] == 0
    assert len(rows(engine, GlucoseReading)) == 2


def test_the_backlog_skips_what_librelinkup_already_imported(
    client: TestClient, engine: Engine
) -> None:
    sign_up(client)
    onboard(client)
    session, user = saved_user(engine)
    with session:
        session.add(
            GlucoseReading(
                user_id=user.id,
                measured_at=now() - timedelta(minutes=30),
                value_mgdl=140,
                source=ReadingSource.CGM,
            )
        )
        session.commit()
    phone = connect(client)
    response = client.post("/api/v1/entries", headers=phone, json=entries(*[100] * 60))
    assert response.json()["added"] == 30


@pytest.mark.parametrize(("body", "code"), [("not json", 400), ("[]", 200), ('{"a": 1}', 200)])
def test_odd_bodies(client: TestClient, phone: dict[str, str], body: str, code: int) -> None:
    assert client.post("/api/v1/entries", headers=phone, content=body).status_code == code


def test_a_huge_body_is_refused(client: TestClient, phone: dict[str, str]) -> None:
    body = b" " * (MAX_BODY_BYTES + 1)
    assert client.post("/api/v1/entries", headers=phone, content=body).status_code == 413


# ---------- alerts ----------


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[PushPayload] = []

    def send(self, target: PushTarget, payload: PushPayload) -> None:
        self.sent.append(payload)


def test_a_low_is_pushed_at_once(engine: Engine) -> None:
    sender = RecordingSender()
    settings = Settings(environment="test", secret_key="k")
    with TestClient(create_app(settings, engine, push_sender=sender)) as client:
        sign_up(client)
        onboard(client)
        phone = connect(client)
        session, user = saved_user(engine)
        with session:
            subscribe(
                session, user, endpoint="https://push.example/a", p256dh="k", auth="a", now=now()
            )
            session.commit()
        client.post("/api/v1/entries", headers=phone, json=entries(90, 66))
        client.post(
            "/api/v1/entries", headers=phone, json=entries(64, newest=now() + timedelta(minutes=1))
        )
    assert [p.title for p in sender.sent] == ["Low glucose"]


def test_an_old_backlog_does_not_alert(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    old = entries(50, 50, newest=now() - timedelta(hours=2))
    assert client.post("/api/v1/entries", headers=phone, json=old).json()["added"] == 2
    assert rows(engine, Notification) == []


def test_silence_from_the_phone_is_noticed(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    import httpx

    from glucobalance.cgm_service import CGMRuntime

    client.post("/api/v1/entries", headers=phone, json=entries(120))
    with httpx.Client() as http:
        runtime = CGMRuntime(http=http, box=None)
        later = now() + timedelta(minutes=20)
        assert run_cgm_tick(make_session_factory(engine), None, runtime, now=later) == 1
    [note] = rows(engine, Notification)
    assert note.title == "No new CGM readings"


# ---------- journal ----------


def test_insulin_and_carbs_are_imported(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    for item in (
        journal("a", notes="Rapid-Acting", insulin=4.5, insulinType="Fiasp"),
        journal("b", notes="Long-Acting", insulin=18, insulinType="Toujeo"),
        journal("c", carbs=45),
    ):
        assert client.delete(f"/api/v1/treatments/{item['_id']}", headers=phone).status_code == 200
        assert client.put("/api/v1/treatments", headers=phone, json=item).status_code == 200
    assert [(d.units, d.insulin_type, d.kind) for d in rows(engine, InsulinDose)] == [
        (Decimal("4.5"), InsulinType.RAPID, DoseKind.BOLUS),
        (Decimal(18), InsulinType.LONG, DoseKind.BASAL),
    ]
    assert [c.grams for c in rows(engine, CarbEntry)] == [Decimal(45)]
    today = client.get("/today").text + client.get("/logbook").text
    assert "4.5 units" in today
    assert "45 g carbs" in today


def test_a_changed_entry_replaces_the_old_one_and_a_deleted_one_goes(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    client.put("/api/v1/treatments", headers=phone, json=journal(insulin=4))
    client.put("/api/v1/treatments", headers=phone, json=journal(insulin=6))
    assert [d.units for d in rows(engine, InsulinDose)] == [Decimal(6)]
    client.put("/api/v1/treatments", headers=phone, json=journal(carbs=30))
    assert rows(engine, InsulinDose) == []
    entry_id = journal()["_id"]
    assert client.delete(f"/api/v1/treatments/{entry_id}", headers=phone).json()["n"] == 1
    assert rows(engine, CarbEntry) == []


def test_a_dose_logged_in_both_apps_counts_once(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    session, user = saved_user(engine)
    with session:
        session.add(
            InsulinDose(
                user_id=user.id,
                taken_at=now() - timedelta(minutes=8),
                units=Decimal(4),
                insulin_type=InsulinType.RAPID,
                kind=DoseKind.BOLUS,
            )
        )
        session.commit()
    sent = client.put("/api/v1/treatments", headers=phone, json=journal(insulin=4))
    assert sent.json() == {"status": 200, "added": 0}
    # Deleting it on the phone does not touch the dose logged here.
    client.delete(f"/api/v1/treatments/{journal()['_id']}", headers=phone)
    assert len(rows(engine, InsulinDose)) == 1

    client.put("/api/v1/treatments", headers=phone, json=journal("other", insulin=2))
    assert len(rows(engine, InsulinDose)) == 2


def test_an_imported_dose_counts_as_insulin_on_board_even_above_the_max_bolus(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    ahead = journal(insulin=15, date=ms(now() + timedelta(minutes=3)))
    client.put("/api/v1/treatments", headers=phone, json=ahead)
    doses = rows(engine, InsulinDose)
    assert doses[0].taken_at <= datetime.now(UTC)
    assert insulin_on_board(doses, datetime.now(UTC), 240) > Decimal("14.9")


# ---------- a value every minute ----------


def add_minutes(session: Session, user: User, count: int, end: datetime) -> None:
    session.add_all(
        GlucoseReading(
            user_id=user.id,
            measured_at=end - timedelta(minutes=i),
            value_mgdl=100 + i % 50,
            source=ReadingSource.GLUCOASSIST,
        )
        for i in range(count)
    )


def test_statistics_use_one_sensor_value_per_five_minutes(
    client: TestClient, engine: Engine, phone: dict[str, str]
) -> None:
    end = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    session, user = saved_user(engine)
    with session:
        add_minutes(session, user, 60, end)
        for minute in (1, 2):  # logged by hand: both are kept
            session.add(
                GlucoseReading(
                    user_id=user.id,
                    measured_at=end - timedelta(minutes=minute),
                    value_mgdl=130,
                    source=ReadingSource.MANUAL,
                )
            )
        session.commit()
        repository = GlucoseRepository(session)
        window = (user.id, end - timedelta(hours=1), end + timedelta(seconds=1))
        sampled = repository.sampled_between(*window)
        assert len(repository.between(*window)) == 62
        manual = [r for r in sampled if r.source is ReadingSource.MANUAL]
        sensor = [int(r.measured_at.timestamp()) // 300 for r in sampled if r not in manual]
        assert len(manual) == 2
        assert len(sensor) == len(set(sensor)) == 13
        assert [r.measured_at for r in sampled] == sorted(r.measured_at for r in sampled)


def test_the_body_can_be_one_reading(client: TestClient, phone: dict[str, str]) -> None:
    body = json.dumps(entries(120)[0])
    assert client.post("/api/v1/entries.json", headers=phone, content=body).json()["added"] == 1
