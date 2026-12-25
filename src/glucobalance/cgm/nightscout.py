"""Reading what a phone app sends to a Nightscout server. Pure functions, no database.

Nightscout is an open-source server for people who share their CGM data. Many phone apps can
send to one, GlucoAssist among them, so understanding its messages connects them all without a
protocol of our own (ADR 0023). Two messages matter here:

- ``entries``: sensor values, each with ``date`` (milliseconds since 1970, UTC), ``sgv`` (sensor
  glucose value, always mg/dL) and ``direction`` (the trend arrow as a word);
- ``treatments``: insulin in units or carbs in grams, each with the sender's own ``_id``.

The data comes from outside, so everything is checked: an item that makes no sense is left out
and never stops the others.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from glucobalance.cgm.base import CGMReading
from glucobalance.entries import FUTURE_ALLOWANCE
from glucobalance.models import InsulinType, Trend

ID_MAX_LENGTH = 64
# Sensors show LO and HI outside this range. Some apps send a number just beyond it then: a real
# low that must not be lost, so it is kept as the limit itself. Under MIN_SGV it is an error code.
LO_MGDL = 40
HI_MGDL = 500
MIN_SGV = 20
MAX_UNITS = Decimal(100)
MAX_CARBS_G = Decimal(300)

_TRENDS = {
    "DoubleUp": Trend.RISING_FAST,
    "SingleUp": Trend.RISING_FAST,
    "FortyFiveUp": Trend.RISING,
    "Flat": Trend.STEADY,
    "FortyFiveDown": Trend.FALLING,
    "SingleDown": Trend.FALLING_FAST,
    "DoubleDown": Trend.FALLING_FAST,
}


@dataclass(frozen=True, slots=True)
class Treatment:
    """Insulin or carbs from the sender's journal; exactly one of the two amounts is set."""

    external_id: str
    at: datetime
    units: Decimal | None = None
    insulin_type: InsulinType = InsulinType.RAPID
    carbs_g: Decimal | None = None


def _items(payload: Any) -> list[dict[str, Any]]:
    """The message as a list: senders may send one object instead of a list."""
    items = payload if isinstance(payload, list) else [payload]
    return [item for item in items if isinstance(item, dict)]


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _moment(item: dict[str, Any], now: datetime) -> datetime | None:
    """The item's ``date``, unless it is missing, impossible or in the future."""
    milliseconds = _number(item.get("date"))
    if milliseconds is None or milliseconds <= 0:
        return None
    try:
        at = datetime.fromtimestamp(milliseconds / 1000, UTC).replace(microsecond=0)
    except (OverflowError, OSError, ValueError):
        return None
    return at if at <= now + FUTURE_ALLOWANCE else None


def parse_entries(payload: Any, *, now: datetime) -> list[CGMReading]:
    """The sensor values in an ``entries`` message, oldest first."""
    readings: dict[datetime, CGMReading] = {}
    for item in _items(payload):
        if item.get("type", "sgv") != "sgv":
            continue  # finger-stick checks and calibrations
        at, value = _moment(item, now), _number(item.get("sgv"))
        if at is None or value is None or value < MIN_SGV:
            continue
        direction = item.get("direction")
        readings[at] = CGMReading(
            measured_at=at,
            value_mgdl=min(max(round(value), LO_MGDL), HI_MGDL),
            trend=_TRENDS.get(direction) if isinstance(direction, str) else None,
        )
    return [readings[at] for at in sorted(readings)]


def _amount(value: object, step: str, most: Decimal) -> Decimal | None:
    number = _number(value)
    if number is None:
        return None
    amount = Decimal(str(number)).quantize(Decimal(step), rounding=ROUND_HALF_UP)
    return amount if 0 < amount <= most else None


def parse_treatments(payload: Any, *, now: datetime, max_age: timedelta) -> list[Treatment]:
    """The insulin and carbs in a ``treatments`` message. Notes and other kinds are left out."""
    found = []
    for item in _items(payload):
        external_id, at = item.get("_id"), _moment(item, now)
        if not isinstance(external_id, str) or not 0 < len(external_id) <= ID_MAX_LENGTH:
            continue
        if at is None or at < now - max_age:
            continue
        units = _amount(item.get("insulin"), "0.01", MAX_UNITS)
        carbs = _amount(item.get("carbs"), "0.1", MAX_CARBS_G)
        if units is not None:
            long_acting = str(item.get("notes") or "").lower().startswith("long")
            kind = InsulinType.LONG if long_acting else InsulinType.RAPID
            found.append(Treatment(external_id, at, units=units, insulin_type=kind))
        elif carbs is not None:
            found.append(Treatment(external_id, at, carbs_g=carbs))
    return found
