"""Turn raw form strings into ``SettingsInput``.

Users type glucose values in their chosen unit; this module converts them to mg/dL. Every
problem is raised as ``SettingsError`` with a message that can be shown on the page.

mmol/L with one decimal is coarser than whole mg/dL, so a value that was only displayed and
sent back would drift (44 mg/dL shows as 2.4, which reads as 43). ``parse_settings`` therefore
takes the saved settings and keeps the exact value of every field that was not edited.
"""

from collections.abc import Mapping
from datetime import time
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from glucobalance.models import DeliveryMode, DisplayUnit, MonitoringMode
from glucobalance.settings_service import SettingsError, SettingsInput, TimeBlockInput, validate
from glucobalance.units import mgdl_to_mmoll, mmoll_to_mgdl

BLOCK_ROWS = 6
DEFAULT_BLOCK = TimeBlockInput(time(0, 0), Decimal("10"), 40)


def _enum[E: StrEnum](enum_class: type[E], raw: str, label: str) -> E:
    try:
        return enum_class(raw)
    except ValueError:
        raise SettingsError(f"Choose a value for {label}.") from None


def _decimal(raw: str, label: str) -> Decimal:
    try:
        value = Decimal(raw.strip().replace(",", "."))
    except InvalidOperation:
        raise SettingsError(f"Enter a number for {label}.") from None
    if not value.is_finite():
        raise SettingsError(f"Enter a number for {label}.")
    return value


def _whole_days(raw: str | None, default: int, label: str) -> int:
    """Whole days from a form field; a missing field (onboarding) keeps the default."""
    if raw is None:
        return default
    value = _decimal(raw, label)
    if value != value.to_integral_value():
        raise SettingsError(f"Enter whole days for {label}.")
    return int(value)


def _shown(mgdl: int, unit: DisplayUnit) -> str:
    return f"{mgdl_to_mmoll(mgdl):.1f}" if unit is DisplayUnit.MMOLL else str(mgdl)


def _glucose_mgdl(raw: str, unit: DisplayUnit, label: str, saved: int | None = None) -> int:
    """A typed glucose value in mg/dL, or exactly ``saved`` when the field still shows it."""
    if saved is not None and raw.strip().replace(",", ".") == _shown(saved, unit):
        return saved
    value = _decimal(raw, label)
    return round(value) if unit is DisplayUnit.MGDL else mmoll_to_mgdl(float(value))


def _time(raw: str) -> time:
    try:
        hours, minutes = raw.strip().split(":")
        return time(int(hours), int(minutes))
    except ValueError:
        raise SettingsError("Enter block start times as HH:MM.") from None


def parse_time_blocks(
    form: Mapping[str, str], unit: DisplayUnit, saved: Mapping[time, int] | None = None
) -> tuple[TimeBlockInput, ...]:
    """The filled-in rows. ``saved`` is the ISF in mg/dL per block start before this form."""
    saved = saved or {}
    blocks: list[TimeBlockInput] = []
    for row in range(BLOCK_ROWS):
        start = form.get(f"block_start_{row}", "").strip()
        icr = form.get(f"block_icr_{row}", "").strip()
        isf = form.get(f"block_isf_{row}", "").strip()
        if not (start or icr or isf):
            continue
        if not (start and icr and isf):
            raise SettingsError(
                "Fill in the start time, carb ratio and sensitivity for each block."
            )
        at = _time(start)
        blocks.append(
            TimeBlockInput(
                at,
                _decimal(icr, "the carb ratio"),
                _glucose_mgdl(isf, unit, "ISF", saved.get(at)),
            )
        )
    return tuple(blocks)


def _values_changed(form: Mapping[str, str], saved: SettingsInput) -> bool:
    """Was a glucose value edited in a form that shows ``saved``?"""
    shown = settings_to_form(saved)
    names = ["target_low", "target_high"]
    for row in range(BLOCK_ROWS):
        names += [f"block_start_{row}", f"block_isf_{row}"]
    return any(form.get(name, "").strip() != shown.get(name, "") for name in names)


def parse_settings(
    form: Mapping[str, str], *, require_blocks: bool = True, saved: SettingsInput | None = None
) -> SettingsInput:
    """Parse and validate a full settings form.

    ``saved`` is what the form was filled with (the settings page). When the user switches the
    unit, the values on the page are still in the old one: they are kept, not reread, and
    editing them in the same step is refused, because 5.5 mmol/L read as mg/dL would make
    every correction 18 times too big.

    With ``require_blocks=False`` (an early wizard step) a placeholder block stands in when
    none was entered yet, so the other values can still be checked.
    """
    unit = _enum(DisplayUnit, form.get("display_unit", ""), "glucose units")
    typed_unit = unit
    if saved is not None and saved.display_unit is not unit:
        if _values_changed(form, saved):
            raise SettingsError(
                "Change the glucose units on their own and save. The values are converted for you,"
                " and you can edit them after that."
            )
        typed_unit = saved.display_unit
    saved_isf = {b.start_time: b.isf_mgdl for b in saved.time_blocks} if saved else {}
    blocks = parse_time_blocks(form, typed_unit, saved_isf)
    if not blocks and not require_blocks:
        blocks = (DEFAULT_BLOCK,)
    data = SettingsInput(
        delivery_mode=_enum(DeliveryMode, form.get("delivery_mode", ""), "insulin delivery"),
        monitoring_mode=_enum(
            MonitoringMode, form.get("monitoring_mode", ""), "glucose monitoring"
        ),
        display_unit=unit,
        target_low_mgdl=_glucose_mgdl(
            form.get("target_low", ""),
            typed_unit,
            "the low target",
            saved.target_low_mgdl if saved else None,
        ),
        target_high_mgdl=_glucose_mgdl(
            form.get("target_high", ""),
            typed_unit,
            "the high target",
            saved.target_high_mgdl if saved else None,
        ),
        insulin_action_minutes=round(
            _decimal(form.get("insulin_action_hours", ""), "the insulin action time") * 60
        ),
        max_bolus_units=_decimal(form.get("max_bolus_units", ""), "the maximum bolus"),
        dose_step_units=_decimal(form.get("dose_step_units", ""), "the dose step"),
        clinician_contact=form.get("clinician_contact", "").strip() or None,
        time_blocks=blocks,
        timezone=form.get("timezone", "").strip() or "UTC",
        site_rest_days=_whole_days(form.get("site_rest_days"), 14, "the site rest period"),
        set_change_days=_whole_days(form.get("set_change_days"), 3, "the set change interval"),
    )
    validate(data)
    return data


def settings_to_form(data: SettingsInput) -> dict[str, str]:
    """The inverse of ``parse_settings``: the form values that show ``data`` in its unit."""

    def glucose(mgdl: int) -> str:
        return _shown(mgdl, data.display_unit)

    form = {
        "delivery_mode": data.delivery_mode.value,
        "monitoring_mode": data.monitoring_mode.value,
        "display_unit": data.display_unit.value,
        "target_low": glucose(data.target_low_mgdl),
        "target_high": glucose(data.target_high_mgdl),
        "insulin_action_hours": format(
            (Decimal(data.insulin_action_minutes) / 60).normalize(), "f"
        ),
        "max_bolus_units": format(data.max_bolus_units.normalize(), "f"),
        "dose_step_units": format(data.dose_step_units.normalize(), "f"),
        "clinician_contact": data.clinician_contact or "",
        "timezone": data.timezone,
        "site_rest_days": str(data.site_rest_days),
        "set_change_days": str(data.set_change_days),
    }
    for row, block in enumerate(data.time_blocks[:BLOCK_ROWS]):
        form[f"block_start_{row}"] = f"{block.start_time:%H:%M}"
        form[f"block_icr_{row}"] = format(block.icr_grams_per_unit.normalize(), "f")
        form[f"block_isf_{row}"] = glucose(block.isf_mgdl)
    return form


def parse_choices(form: Mapping[str, str]) -> None:
    """Check only the three onboarding choices (the first wizard step)."""
    _enum(DisplayUnit, form.get("display_unit", ""), "glucose units")
    _enum(DeliveryMode, form.get("delivery_mode", ""), "insulin delivery")
    _enum(MonitoringMode, form.get("monitoring_mode", ""), "glucose monitoring")
