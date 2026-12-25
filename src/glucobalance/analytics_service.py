"""Puts the analytics together for one user and period.

The page and the PDF report both call ``build_analytics`` so they always show the same numbers.
All the maths lives in ``stats``, ``agp``, ``patterns`` and ``site_performance``; this module
only loads the data and calls them.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from glucobalance.agp import AgpPoint, agp_profile
from glucobalance.models import CarbEntry, DisplayUnit, MonitoringMode, ReadingSource, User
from glucobalance.patterns import LOW_MGDL, Finding, detect_patterns
from glucobalance.repositories import (
    CarbRepository,
    GlucoseRepository,
    HypoRepository,
    SiteRepository,
)
from glucobalance.site_performance import SitePerformance, SiteUseRecord, site_performance
from glucobalance.stats import (
    GlucoseStats,
    PeriodAverage,
    compute_stats,
    low_episodes,
    time_of_day_averages,
)
from glucobalance.timeline import day_bounds

PERIOD_CHOICES = (14, 30)


@dataclass(frozen=True, slots=True)
class Analytics:
    """Everything shown for one period, in mg/dL (display conversion happens at the edges)."""

    days: int
    first_day: date  # local days, both included
    last_day: date
    unit: DisplayUnit
    low: int
    high: int
    mode: MonitoringMode
    zone: ZoneInfo
    stats: GlucoseStats | None
    low_episodes: int
    agp: list[AgpPoint]
    periods: list[PeriodAverage]
    findings: list[Finding]
    sites: list[SitePerformance]
    low_times: tuple[datetime, ...] = ()  # every reading under the hypo limit
    simulated: bool = False  # the only readings in the period come from the simulator

    @property
    def show_agp(self) -> bool:
        """The AGP needs a CGM; glucometer users get the time-of-day averages instead."""
        return self.mode is MonitoringMode.CGM and bool(self.agp)


def _meals(session: Session, user: User, start: datetime, end: datetime) -> list[CarbEntry]:
    """The carbs eaten as food: carbs taken to treat a low are not a meal.

    Juice for a low at 06:00 would otherwise count as breakfast, and the rebound after it as a
    "high after breakfast" that asks for more insulin.
    """
    treatments = {
        (t.treated_at, t.carbs_grams) for t in HypoRepository(session).between(user.id, start, end)
    }
    return [
        c
        for c in CarbRepository(session).between(user.id, start, end)
        if (c.eaten_at, c.grams) not in treatments
    ]


def build_analytics(session: Session, user: User, *, days: int, now: datetime) -> Analytics:
    """The analytics for the last ``days`` local days up to and including today."""
    settings = user.settings
    if settings is None:
        raise ValueError("the user has not finished onboarding")
    zone = ZoneInfo(settings.timezone)
    last_day = now.astimezone(zone).date()
    first_day = last_day - timedelta(days=days - 1)
    start = day_bounds(first_day, zone)[0]
    end = day_bounds(last_day, zone)[1]

    readings = GlucoseRepository(session).sampled_between(user.id, start, end)
    real = [r for r in readings if r.source is not ReadingSource.SIMULATED]
    simulated = bool(readings) and not real
    readings = real or readings  # never mix the simulator into real figures
    carbs = _meals(session, user, start, end)
    uses = SiteRepository(session).uses_between(user.id, start, end)
    mode = settings.monitoring_mode
    return Analytics(
        days=days,
        first_day=first_day,
        last_day=last_day,
        unit=settings.display_unit,
        low=settings.target_low_mgdl,
        high=settings.target_high_mgdl,
        mode=mode,
        zone=zone,
        stats=compute_stats(
            readings,
            low=settings.target_low_mgdl,
            high=settings.target_high_mgdl,
            days=days,
            mode=mode,
        ),
        low_episodes=low_episodes(readings, limit=LOW_MGDL),
        agp=agp_profile(readings, zone) if mode is MonitoringMode.CGM else [],
        periods=time_of_day_averages(readings, zone),
        findings=detect_patterns(readings, carbs, zone, high=settings.target_high_mgdl),
        sites=site_performance([SiteUseRecord(code, used_at) for code, used_at in uses], readings),
        low_times=tuple(r.measured_at for r in readings if r.value_mgdl < LOW_MGDL),
        simulated=simulated,
    )


def parse_days(raw: str | None) -> int:
    """The period from a query string; anything but 14 or 30 falls back to 14."""
    try:
        days = int(raw) if raw else PERIOD_CHOICES[0]
    except ValueError:
        return PERIOD_CHOICES[0]
    return days if days in PERIOD_CHOICES else PERIOD_CHOICES[0]
