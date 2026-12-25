"""Repositories: the only place that builds database queries.

Each repository wraps a session. Repositories ``flush`` (send SQL, get ids) but never
``commit``; the caller decides when one unit of work is finished.
Time ranges are half-open: ``start <= t < end``.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import extract, func, or_, select
from sqlalchemy.orm import Session

from glucobalance.db import Base
from glucobalance.models import (
    BodySite,
    CarbEntry,
    CGMConnection,
    FavouriteMeal,
    GlucoseReading,
    HypoTreatment,
    InsulinDose,
    Note,
    Notification,
    PushSubscription,
    ReadingSource,
    Reminder,
    ReminderKind,
    SiteBlock,
    SitePreference,
    SitePurpose,
    SiteUse,
    User,
)

# One sensor value per this many seconds in ``sampled_between``.
SAMPLE_SECONDS = 5 * 60


def _check_range(start: datetime, end: datetime) -> None:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("naive datetime in a time range: attach a timezone (use UTC)")


def _owner_id(reading: GlucoseReading) -> int:
    # A reading built with ``user=...`` has no user_id until it is flushed.
    return reading.user_id if reading.user_id is not None else reading.user.id


class Repository[M: Base]:
    """Shared ``add`` and ``get`` for one model class."""

    model: type[M]

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, obj: M) -> M:
        self.session.add(obj)
        self.session.flush()
        return obj

    def get(self, id: int) -> M | None:
        return self.session.get(self.model, id)


class TimedRepository[M: Base](Repository[M]):
    """For models that belong to a user and a moment (``moment`` names the time column)."""

    moment: ClassVar[str]

    def _in_range(self, user_id: int, start: datetime, end: datetime) -> tuple[Any, ...]:
        _check_range(start, end)
        model: Any = self.model
        moment = getattr(model, self.moment)
        return (model.user_id == user_id, moment >= start, moment < end)

    def count_between(self, user_id: int, start: datetime, end: datetime, *where: Any) -> int:
        query = select(func.count()).select_from(self.model)
        in_range = self._in_range(user_id, start, end)
        return self.session.scalar(query.where(*in_range, *where)) or 0

    def newest_between(
        self, user_id: int, start: datetime, end: datetime, *where: Any, limit: int
    ) -> Sequence[M]:
        """The newest ``limit`` rows, newest first."""
        model: Any = self.model
        return self.session.scalars(
            select(self.model)
            .where(*self._in_range(user_id, start, end), *where)
            .order_by(getattr(model, self.moment).desc(), model.id.desc())
            .limit(limit)
        ).all()


class UserRepository(Repository[User]):
    model = User

    def get_by_email(self, email: str) -> User | None:
        return self.session.scalars(select(User).where(User.email == email)).one_or_none()


class GlucoseRepository(TimedRepository[GlucoseReading]):
    model = GlucoseReading
    moment = "measured_at"

    def between(self, user_id: int, start: datetime, end: datetime) -> Sequence[GlucoseReading]:
        _check_range(start, end)
        return self.session.scalars(
            select(GlucoseReading)
            .where(
                GlucoseReading.user_id == user_id,
                GlucoseReading.measured_at >= start,
                GlucoseReading.measured_at < end,
            )
            .order_by(GlucoseReading.measured_at)
        ).all()

    def latest(self, user_id: int) -> GlucoseReading | None:
        return self.session.scalars(
            select(GlucoseReading)
            .where(GlucoseReading.user_id == user_id)
            .order_by(GlucoseReading.measured_at.desc())
            .limit(1)
        ).first()

    def sampled_between(
        self, user_id: int, start: datetime, end: datetime
    ) -> Sequence[GlucoseReading]:
        """Like ``between``, with at most one sensor value per source and 5-minute slot.

        GlucoAssist sends a value every minute. For statistics and long lists that is five times
        the work for the same picture, and it would weigh its days five times as much as others.
        Readings logged by hand are all kept.
        """
        _check_range(start, end)
        epoch = extract("epoch", GlucoseReading.measured_at)
        in_range = (
            GlucoseReading.user_id == user_id,
            GlucoseReading.measured_at >= start,
            GlucoseReading.measured_at < end,
        )
        first_of_slot = (
            select(func.min(GlucoseReading.id))
            .where(*in_range, GlucoseReading.source != ReadingSource.MANUAL)
            .group_by(GlucoseReading.source, epoch - epoch % SAMPLE_SECONDS)
        )
        return self.session.scalars(
            select(GlucoseReading)
            .where(
                *in_range,
                or_(
                    GlucoseReading.source == ReadingSource.MANUAL,
                    GlucoseReading.id.in_(first_of_slot),
                ),
            )
            .order_by(GlucoseReading.measured_at)
        ).all()

    def latest_sensor(self, user_id: int) -> GlucoseReading | None:
        """The newest reading from a real sensor, whichever way it was imported."""
        return self.session.scalars(
            select(GlucoseReading)
            .where(
                GlucoseReading.user_id == user_id,
                GlucoseReading.source.in_((ReadingSource.CGM, ReadingSource.GLUCOASSIST)),
            )
            .order_by(GlucoseReading.measured_at.desc())
            .limit(1)
        ).first()

    def latest_real(self, user_id: int) -> GlucoseReading | None:
        """The newest reading that did not come from the simulator."""
        return self.session.scalars(
            select(GlucoseReading)
            .where(
                GlucoseReading.user_id == user_id,
                GlucoseReading.source != ReadingSource.SIMULATED,
            )
            .order_by(GlucoseReading.measured_at.desc())
            .limit(1)
        ).first()

    def recent(self, user_id: int, limit: int) -> Sequence[GlucoseReading]:
        """The newest ``limit`` readings, newest first."""
        return self.session.scalars(
            select(GlucoseReading)
            .where(GlucoseReading.user_id == user_id)
            .order_by(GlucoseReading.measured_at.desc())
            .limit(limit)
        ).all()

    def latest_between(self, user_id: int, start: datetime, end: datetime) -> GlucoseReading | None:
        """The newest reading in ``[start, end)``, or None."""
        _check_range(start, end)
        return self.session.scalars(
            select(GlucoseReading)
            .where(
                GlucoseReading.user_id == user_id,
                GlucoseReading.measured_at >= start,
                GlucoseReading.measured_at < end,
            )
            .order_by(GlucoseReading.measured_at.desc())
            .limit(1)
        ).first()

    def latest_from(self, user_id: int, source: ReadingSource) -> GlucoseReading | None:
        """The newest reading from one source, such as the CGM."""
        return self.session.scalars(
            select(GlucoseReading)
            .where(GlucoseReading.user_id == user_id, GlucoseReading.source == source)
            .order_by(GlucoseReading.measured_at.desc())
            .limit(1)
        ).first()

    def add_new(self, readings: Iterable[GlucoseReading]) -> int:
        """Add readings not stored yet (same user, source and time); return how many were added.

        Makes imports idempotent: running the same CGM import twice adds nothing the second time.
        """
        batch = list(readings)
        if not batch:
            return 0
        times = [r.measured_at for r in batch]
        stored = {
            (user_id, source, measured_at)
            for user_id, source, measured_at in self.session.execute(
                select(
                    GlucoseReading.user_id, GlucoseReading.source, GlucoseReading.measured_at
                ).where(
                    GlucoseReading.user_id.in_({_owner_id(r) for r in batch}),
                    GlucoseReading.measured_at >= min(times),
                    GlucoseReading.measured_at <= max(times),
                )
            )
        }
        added = 0
        for r in batch:
            key = (_owner_id(r), r.source, r.measured_at)
            if key in stored:
                continue
            stored.add(key)
            self.session.add(r)
            added += 1
        self.session.flush()
        return added


class InsulinRepository(TimedRepository[InsulinDose]):
    model = InsulinDose
    moment = "taken_at"

    def between(self, user_id: int, start: datetime, end: datetime) -> Sequence[InsulinDose]:
        _check_range(start, end)
        return self.session.scalars(
            select(InsulinDose)
            .where(
                InsulinDose.user_id == user_id,
                InsulinDose.taken_at >= start,
                InsulinDose.taken_at < end,
            )
            .order_by(InsulinDose.taken_at)
        ).all()


class CarbRepository(TimedRepository[CarbEntry]):
    model = CarbEntry
    moment = "eaten_at"

    def between(self, user_id: int, start: datetime, end: datetime) -> Sequence[CarbEntry]:
        _check_range(start, end)
        return self.session.scalars(
            select(CarbEntry)
            .where(
                CarbEntry.user_id == user_id,
                CarbEntry.eaten_at >= start,
                CarbEntry.eaten_at < end,
            )
            .order_by(CarbEntry.eaten_at)
        ).all()


class NoteRepository(TimedRepository[Note]):
    model = Note
    moment = "noted_at"

    def between(self, user_id: int, start: datetime, end: datetime) -> Sequence[Note]:
        _check_range(start, end)
        return self.session.scalars(
            select(Note)
            .where(Note.user_id == user_id, Note.noted_at >= start, Note.noted_at < end)
            .order_by(Note.noted_at)
        ).all()


class SiteRepository(Repository[BodySite]):
    model = BodySite

    def all(self) -> Sequence[BodySite]:
        return self.session.scalars(select(BodySite).order_by(BodySite.code)).all()

    def get_by_code(self, code: str) -> BodySite | None:
        return self.session.scalars(select(BodySite).where(BodySite.code == code)).one_or_none()

    def add_use(self, use: SiteUse) -> SiteUse:
        self.session.add(use)
        self.session.flush()
        return use

    def last_used(self, user_id: int, purpose: SitePurpose) -> dict[int, datetime]:
        """Map each site id to the last time it was used for ``purpose`` (unused sites absent)."""
        rows = self.session.execute(
            select(SiteUse.site_id, func.max(SiteUse.used_at))
            .where(SiteUse.user_id == user_id, SiteUse.purpose == purpose)
            .group_by(SiteUse.site_id)
        )
        return {site_id: used_at for site_id, used_at in rows}

    def last_use(self, user_id: int, purpose: SitePurpose) -> SiteUse | None:
        """The most recent use for ``purpose``, or ``None``."""
        return self.session.scalars(
            select(SiteUse)
            .where(SiteUse.user_id == user_id, SiteUse.purpose == purpose)
            .order_by(SiteUse.used_at.desc(), SiteUse.id.desc())
            .limit(1)
        ).one_or_none()

    def use_counts(self, user_id: int, start: datetime, end: datetime) -> dict[str, int]:
        """Uses per site code in ``[start, end)``, any purpose (unused sites absent)."""
        _check_range(start, end)
        rows = self.session.execute(
            select(BodySite.code, func.count(SiteUse.id))
            .join(SiteUse.site)
            .where(SiteUse.user_id == user_id, SiteUse.used_at >= start, SiteUse.used_at < end)
            .group_by(BodySite.code)
        )
        return {code: count for code, count in rows}

    def uses_between(
        self, user_id: int, start: datetime, end: datetime
    ) -> list[tuple[str, datetime]]:
        """``(site code, used_at)`` for insulin delivery in ``[start, end)``, oldest first.

        Sensor placements are left out: a sensor does not deliver insulin, so it says nothing
        about how a site affects glucose.
        """
        _check_range(start, end)
        rows = self.session.execute(
            select(BodySite.code, SiteUse.used_at)
            .join(SiteUse.site)
            .where(
                SiteUse.user_id == user_id,
                SiteUse.used_at >= start,
                SiteUse.used_at < end,
                SiteUse.purpose != SitePurpose.CGM_SENSOR,
            )
            .order_by(SiteUse.used_at, SiteUse.id)
        )
        return [(code, used_at) for code, used_at in rows]

    def active_blocks(self, user_id: int, now: datetime) -> Sequence[SiteBlock]:
        """Blocks in force at ``now`` (started, and not yet ended), ordered by site code."""
        return self.session.scalars(
            select(SiteBlock)
            .join(SiteBlock.site)
            .where(
                SiteBlock.user_id == user_id,
                SiteBlock.blocked_at <= now,
                (SiteBlock.until.is_(None)) | (SiteBlock.until > now),
            )
            .order_by(BodySite.code, SiteBlock.id)
        ).all()

    def add_block(self, block: SiteBlock) -> SiteBlock:
        self.session.add(block)
        self.session.flush()
        return block

    def weights(self, user_id: int) -> dict[int, SitePreference]:
        """The user's preference for each site id they have set one for."""
        rows = self.session.scalars(select(SitePreference).where(SitePreference.user_id == user_id))
        return {pref.site_id: pref for pref in rows}

    def add_preference(self, preference: SitePreference) -> SitePreference:
        self.session.add(preference)
        self.session.flush()
        return preference


class ReminderRepository(Repository[Reminder]):
    model = Reminder

    def active_for(self, user_id: int) -> Sequence[Reminder]:
        return self.session.scalars(
            select(Reminder)
            .where(Reminder.user_id == user_id, Reminder.active.is_(True))
            .order_by(Reminder.id)
        ).all()

    def for_user(self, user_id: int) -> Sequence[Reminder]:
        return self.session.scalars(
            select(Reminder).where(Reminder.user_id == user_id).order_by(Reminder.id)
        ).all()

    def get_owned(self, user_id: int, reminder_id: int) -> Reminder | None:
        return self.session.scalars(
            select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id)
        ).one_or_none()

    def of_kind(self, user_id: int, kind: ReminderKind) -> Reminder | None:
        return self.session.scalars(
            select(Reminder)
            .where(Reminder.user_id == user_id, Reminder.kind == kind)
            .order_by(Reminder.id)
            .limit(1)
        ).one_or_none()

    def due(self, now: datetime) -> Sequence[Reminder]:
        """Active reminders whose raw due time has passed, across all users."""
        return self.session.scalars(
            select(Reminder)
            .where(
                Reminder.active.is_(True),
                Reminder.next_due_at.is_not(None),
                Reminder.next_due_at <= now,
            )
            .order_by(Reminder.next_due_at, Reminder.id)
        ).all()

    def delete(self, reminder: Reminder) -> None:
        self.session.delete(reminder)
        self.session.flush()


class NotificationRepository(Repository[Notification]):
    model = Notification

    def recent(self, user_id: int, limit: int) -> Sequence[Notification]:
        return self.session.scalars(
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
        ).all()

    def get_owned(self, user_id: int, notification_id: int) -> Notification | None:
        return self.session.scalars(
            select(Notification).where(
                Notification.id == notification_id, Notification.user_id == user_id
            )
        ).one_or_none()

    def unread(self, user_id: int) -> Sequence[Notification]:
        return self.session.scalars(
            select(Notification).where(
                Notification.user_id == user_id, Notification.read_at.is_(None)
            )
        ).all()

    def last_titled(self, user_id: int, title: str) -> datetime | None:
        """When a notification with this title was last created."""
        return self.session.scalar(
            select(func.max(Notification.created_at)).where(
                Notification.user_id == user_id, Notification.title == title
            )
        )

    def unread_count(self, user_id: int) -> int:
        return len(self.unread(user_id))


class PushSubscriptionRepository(Repository[PushSubscription]):
    model = PushSubscription

    def for_user(self, user_id: int) -> Sequence[PushSubscription]:
        return self.session.scalars(
            select(PushSubscription)
            .where(PushSubscription.user_id == user_id)
            .order_by(PushSubscription.id)
        ).all()

    def by_endpoint(self, endpoint: str) -> PushSubscription | None:
        return self.session.scalars(
            select(PushSubscription).where(PushSubscription.endpoint == endpoint)
        ).one_or_none()

    def delete(self, subscription: PushSubscription) -> None:
        self.session.delete(subscription)
        self.session.flush()


class FavouriteRepository(Repository[FavouriteMeal]):
    model = FavouriteMeal

    def for_user(self, user_id: int) -> Sequence[FavouriteMeal]:
        """The user's favourites, sorted by name ignoring case."""
        return self.session.scalars(
            select(FavouriteMeal)
            .where(FavouriteMeal.user_id == user_id)
            .order_by(func.lower(FavouriteMeal.name), FavouriteMeal.id)
        ).all()

    def get_owned(self, user_id: int, favourite_id: int) -> FavouriteMeal | None:
        return self.session.scalars(
            select(FavouriteMeal).where(
                FavouriteMeal.id == favourite_id, FavouriteMeal.user_id == user_id
            )
        ).one_or_none()

    def find_by_name(self, user_id: int, name: str) -> FavouriteMeal | None:
        """The user's favourite with this name, ignoring case."""
        return self.session.scalars(
            select(FavouriteMeal).where(
                FavouriteMeal.user_id == user_id, func.lower(FavouriteMeal.name) == name.lower()
            )
        ).first()

    def count(self, user_id: int) -> int:
        return (
            self.session.scalar(
                select(func.count())
                .select_from(FavouriteMeal)
                .where(FavouriteMeal.user_id == user_id)
            )
            or 0
        )

    def delete(self, favourite: FavouriteMeal) -> None:
        self.session.delete(favourite)
        self.session.flush()


class HypoRepository(Repository[HypoTreatment]):
    model = HypoTreatment

    def between(self, user_id: int, start: datetime, end: datetime) -> Sequence[HypoTreatment]:
        _check_range(start, end)
        return self.session.scalars(
            select(HypoTreatment)
            .where(
                HypoTreatment.user_id == user_id,
                HypoTreatment.treated_at >= start,
                HypoTreatment.treated_at < end,
            )
            .order_by(HypoTreatment.treated_at)
        ).all()

    def recent(self, user_id: int, limit: int) -> Sequence[HypoTreatment]:
        return self.session.scalars(
            select(HypoTreatment)
            .where(HypoTreatment.user_id == user_id)
            .order_by(HypoTreatment.treated_at.desc(), HypoTreatment.id.desc())
            .limit(limit)
        ).all()


class CGMConnectionRepository(Repository[CGMConnection]):
    model = CGMConnection

    def for_user(self, user_id: int) -> CGMConnection | None:
        return self.session.scalars(
            select(CGMConnection).where(CGMConnection.user_id == user_id)
        ).one_or_none()

    def enabled(self) -> Sequence[CGMConnection]:
        return self.session.scalars(
            select(CGMConnection).where(CGMConnection.enabled.is_(True)).order_by(CGMConnection.id)
        ).all()
