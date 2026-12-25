"""Live glucose alerts from the CGM stream: which alert applies, and whether to send it now.

Pure functions, no database. ``classify`` looks at the newest reading; ``should_send`` keeps
one episode from turning into a notification on every poll: an alert is sent when it starts
and repeated only after its repeat interval while the episode lasts. ``still_on`` lets an
episode end only when glucose is clearly back, so a value wobbling around a limit is one
episode, and ``COOLDOWN`` keeps alternating alerts apart.

A low is always below 70 mg/dL, whatever the user's target range is (ADR 0021). A target that
starts higher adds a milder "below target" alert between the two.

Lows and fast falls are urgent and ignore quiet hours. The others wait.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from glucobalance.models import GlucoseAlertKind, Trend
from glucobalance.patterns import LOW_MGDL

# No new value for this long means the data is stale (design rule 4).
STALE_AFTER = timedelta(minutes=15)

REPEAT_AFTER = {
    GlucoseAlertKind.LOW: timedelta(minutes=15),
    GlucoseAlertKind.FALLING_FAST: timedelta(minutes=30),
    GlucoseAlertKind.BELOW_TARGET: timedelta(hours=1),
    GlucoseAlertKind.HIGH: timedelta(hours=2),
    GlucoseAlertKind.STALE: timedelta(hours=1),
}
# The same alert is not sent again this soon, even when another one came in between. Lows have
# no such limit.
COOLDOWN = {
    GlucoseAlertKind.FALLING_FAST: timedelta(minutes=15),
    GlucoseAlertKind.BELOW_TARGET: timedelta(minutes=30),
    GlucoseAlertKind.HIGH: timedelta(minutes=30),
    GlucoseAlertKind.STALE: timedelta(minutes=30),
}
# How far back inside the limit glucose must be before an episode is over.
RECOVERY_MGDL = 10
URGENT = frozenset({GlucoseAlertKind.LOW, GlucoseAlertKind.FALLING_FAST})


@dataclass(frozen=True, slots=True)
class Latest:
    measured_at: datetime
    value_mgdl: int
    trend: Trend | None


def is_stale(last_reading_at: datetime | None, now: datetime) -> bool:
    return last_reading_at is None or now - last_reading_at > STALE_AFTER


def classify(
    latest: Latest | None, *, low_mgdl: int, high_mgdl: int, now: datetime
) -> GlucoseAlertKind | None:
    """The alert in force now, most serious first: stale, low, falling fast, below target, high.

    ``low_mgdl`` and ``high_mgdl`` are the user's target range; a low is always under 70.
    """
    if latest is None or is_stale(latest.measured_at, now):
        return GlucoseAlertKind.STALE
    if latest.value_mgdl < LOW_MGDL:
        return GlucoseAlertKind.LOW
    if latest.trend is Trend.FALLING_FAST:
        return GlucoseAlertKind.FALLING_FAST
    if latest.value_mgdl < low_mgdl:
        return GlucoseAlertKind.BELOW_TARGET
    if latest.value_mgdl > high_mgdl:
        return GlucoseAlertKind.HIGH
    return None


def still_on(previous: GlucoseAlertKind, latest: Latest, *, low_mgdl: int, high_mgdl: int) -> bool:
    """Is glucose still within ``RECOVERY_MGDL`` of the limit that started this episode?"""
    match previous:
        case GlucoseAlertKind.LOW:
            return latest.value_mgdl < LOW_MGDL + RECOVERY_MGDL
        case GlucoseAlertKind.BELOW_TARGET:
            return latest.value_mgdl < low_mgdl + RECOVERY_MGDL
        case GlucoseAlertKind.HIGH:
            return latest.value_mgdl > high_mgdl - RECOVERY_MGDL
        case _:
            return False


def should_send(
    kind: GlucoseAlertKind,
    *,
    previous: GlucoseAlertKind | None,
    previous_sent_at: datetime | None,
    now: datetime,
    quiet: bool,
    last_same_at: datetime | None = None,
) -> bool:
    """Send when a new episode starts, or when the same one outlasts its repeat interval.

    During quiet hours only urgent alerts are sent. ``last_same_at`` is when this kind of alert
    was last sent, in any episode.
    """
    if quiet and kind not in URGENT:
        return False
    cooldown = COOLDOWN.get(kind)
    if cooldown and last_same_at is not None and now - last_same_at < cooldown:
        return False
    if kind is not previous or previous_sent_at is None:
        return True
    return now - previous_sent_at >= REPEAT_AFTER[kind]
