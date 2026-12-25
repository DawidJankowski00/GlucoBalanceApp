"""Reading Nightscout messages: what GlucoAssist sends, and what must be left out."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from glucobalance.cgm.nightscout import Treatment, parse_entries, parse_treatments
from glucobalance.models import InsulinType, Trend

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
MONTH = timedelta(days=30)


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def entry(value: object = 120, minutes_ago: float = 1, **changes: object) -> dict[str, Any]:
    """An entry with the fields GlucoAssist writes (uploader.cpp, mkuploaditem)."""
    at = NOW - timedelta(minutes=minutes_ago)
    return {
        "type": "sgv",
        "device": "3MH00TESTXX",
        "dateString": f"{at:%Y-%m-%dT%H:%M:%S}.000+0000",
        "date": ms(at),
        "sgv": value,
        "delta": -1.5,
        "direction": "Flat",
        "noise": 1,
        "filtered": 120000,
        "unfiltered": 120000,
        "rssi": 100,
        **changes,
    }


def test_entries_become_readings_oldest_first() -> None:
    first, second = parse_entries([entry(120, 1), entry(110, 2)], now=NOW)
    assert (first.value_mgdl, first.measured_at) == (110, NOW - timedelta(minutes=2))
    assert (second.value_mgdl, second.trend) == (120, Trend.STEADY)


@pytest.mark.parametrize(
    ("direction", "trend"),
    [
        ("DoubleUp", Trend.RISING_FAST),
        ("SingleUp", Trend.RISING_FAST),
        ("FortyFiveUp", Trend.RISING),
        ("Flat", Trend.STEADY),
        ("FortyFiveDown", Trend.FALLING),
        ("SingleDown", Trend.FALLING_FAST),
        ("DoubleDown", Trend.FALLING_FAST),
        ("NOT COMPUTABLE", None),
        (None, None),
        (4, None),
    ],
)
def test_the_trend_arrow(direction: object, trend: Trend | None) -> None:
    [reading] = parse_entries(entry(direction=direction), now=NOW)
    assert reading.trend is trend


@pytest.mark.parametrize(("sent", "kept"), [(39, 40), (25, 40), (501, 500), (40, 40)])
def test_lo_and_hi_are_kept_as_the_limit(sent: int, kept: int) -> None:
    """A sensor that shows LO means a real, deep low: it must reach the alarm."""
    [reading] = parse_entries([entry(sent)], now=NOW)
    assert reading.value_mgdl == kept


@pytest.mark.parametrize(
    "bad",
    [
        entry(type="mbg"),
        entry("120"),
        entry(True),
        entry(None),
        entry(float("nan")),
        entry(10),  # an error code, not a glucose value
        entry(minutes_ago=-10),  # in the future
        entry(date=None),
        entry(date=-5),
        entry(date=10**30),
        "text",
        None,
    ],
)
def test_a_bad_entry_is_left_out_without_stopping_the_others(bad: object) -> None:
    assert [r.value_mgdl for r in parse_entries([bad, entry(120)], now=NOW)] == [120]


@pytest.mark.parametrize("payload", [[], {}, None, 5, "x", [[]]])
def test_messages_without_entries_give_nothing(payload: object) -> None:
    assert parse_entries(payload, now=NOW) == []
    assert parse_treatments(payload, now=NOW, max_age=MONTH) == []


def treatment(**changes: object) -> dict[str, Any]:
    """A journal entry as GlucoAssist writes it (common.cpp, writetreatment)."""
    return {
        "_id": "ba0e12bbbbbbbbbbbbbbbbbb",
        "date": ms(NOW - timedelta(minutes=5)),
        "eventType": "<none>",
        "enteredBy": "Juggluco",
        "created_at": "2026-12-25T11:55:00.000Z",
        "carbs": None,
        "insulin": None,
        **changes,
    }


def test_insulin_and_carbs() -> None:
    at = NOW - timedelta(minutes=5)
    rapid = treatment(notes="Rapid-Acting", insulin=4.5, insulinType="Fiasp")
    long = treatment(_id="b", notes="Long-Acting", insulin=18, insulinType="Toujeo")
    carbs = treatment(_id="c", carbs=45.04)
    assert parse_treatments([rapid, long, carbs], now=NOW, max_age=MONTH) == [
        Treatment(rapid["_id"], at, units=Decimal("4.50"), insulin_type=InsulinType.RAPID),
        Treatment("b", at, units=Decimal("18.00"), insulin_type=InsulinType.LONG),
        Treatment("c", at, carbs_g=Decimal("45.0")),
    ]


@pytest.mark.parametrize(
    "bad",
    [
        treatment(notes="Walk 7"),  # a note is neither insulin nor carbs
        treatment(insulin=0),
        treatment(insulin=-2),
        treatment(insulin=101),
        treatment(insulin="4"),
        treatment(carbs=301),
        treatment(_id=None, insulin=4),
        treatment(_id="", insulin=4),
        treatment(_id="x" * 65, insulin=4),
        treatment(date=ms(NOW - timedelta(days=31)), insulin=4),
        treatment(date=ms(NOW + timedelta(minutes=6)), insulin=4),
    ],
)
def test_other_treatments_are_left_out(bad: dict[str, Any]) -> None:
    assert parse_treatments([bad], now=NOW, max_age=MONTH) == []
