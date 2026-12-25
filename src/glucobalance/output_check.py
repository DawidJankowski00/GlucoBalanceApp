"""The output check (design rule 4): a dose or setting number in a reply must match a tool result.

The assistant never computes a dose, but a model can still invent one. After the model has
written its reply, this module finds every number that is used as a dose or a setting (a
number of insulin units, a carb ratio, a sensitivity factor) and compares it with the numbers
the tools returned in the same turn. One number that no tool returned and the whole reply is
blocked. It is a set of regular expressions, not a model: it cannot be talked out of anything.

A number must match the right *kind* of field (ADR 0021): a dose only a dose field, a setting
only a setting field, and a limit such as the max bolus only when the text calls it a limit.
Otherwise "take 45 units" would pass because the meal had 45 g of carbs.

It reads English and Polish, digits and number words, and ignores Markdown. It is deliberately
strict. A false alarm costs a re-ask; a missed invented dose costs more. Glucose values and
carb amounts are not doses, so they are not checked here.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

# ---------------------------------------------------------------- what the tools returned

DOSE_FIELDS = frozenset({"units", "meal_units", "correction_units", "insulin_on_board_units"})
LIMIT_FIELDS = frozenset({"max_bolus_units", "dose_step_units"})
SETTING_FIELDS = frozenset(
    {"icr_grams_per_unit", "isf_per_unit", "isf_mgdl_per_unit", "current", "proposed"}
)


@dataclass(frozen=True, slots=True)
class Allowed:
    """The numbers a reply may use, by what they are."""

    doses: frozenset[Decimal] = frozenset()
    limits: frozenset[Decimal] = frozenset()
    settings: frozenset[Decimal] = frozenset()


def _field_values(data: Any, fields: frozenset[str]) -> set[Decimal]:
    """Every numeric value stored under one of ``fields``, however deeply nested."""
    found: set[Decimal] = set()
    if isinstance(data, Mapping):
        for key, value in data.items():
            is_number = isinstance(value, int | float | Decimal) and not isinstance(value, bool)
            if key in fields and is_number:
                found.add(Decimal(str(value)).normalize())
            else:
                found |= _field_values(value, fields)
    elif isinstance(data, list | tuple):
        for value in data:
            found |= _field_values(value, fields)
    return found


def allowed_from(results: Iterable[Mapping[str, Any]]) -> Allowed:
    """The allowed numbers from the tool results of one turn."""
    kept = list(results)
    return Allowed(
        doses=frozenset(_field_values(kept, DOSE_FIELDS)),
        limits=frozenset(_field_values(kept, LIMIT_FIELDS)),
        settings=frozenset(_field_values(kept, SETTING_FIELDS)),
    )


# ---------------------------------------------------------------- reading the reply

_NUMBER = r"\d+(?:[.,]\d+)?"
_ONES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "jeden": 1,
    "jedna": 1,
    "jedną": 1,
    "dwa": 2,
    "dwie": 2,
    "trzy": 3,
    "cztery": 4,
    "pięć": 5,
    "sześć": 6,
    "siedem": 7,
    "osiem": 8,
    "dziewięć": 9,
}
_TEENS = {
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "dziesięć": 10,
    "jedenaście": 11,
    "dwanaście": 12,
    "trzynaście": 13,
    "czternaście": 14,
    "piętnaście": 15,
    "szesnaście": 16,
    "siedemnaście": 17,
    "osiemnaście": 18,
    "dziewiętnaście": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "dwadzieścia": 20,
    "trzydzieści": 30,
    "czterdzieści": 40,
    "pięćdziesiąt": 50,
}


def _any(words: Iterable[str]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


_UNIT_WORD = r"(?:units?|iu|u|jednost\w*|jedn|j)"
# Number words directly before a unit, with an optional "and a half": rewritten as digits first,
# so every rule below only has to know digits.
_WORD_NUMBER = re.compile(
    rf"\b(?:(?P<tens>{_any(_TENS)})(?:[\s-]+(?P<tens_one>{_any(_ONES)}))?"
    rf"|(?P<small>{_any(_ONES | _TEENS)}))"
    rf"(?P<half>\s+(?:and\s+a\s+half|i\s+pół))?(?=[\s-]+{_UNIT_WORD}\b)",
    re.IGNORECASE,
)
_HALF_UNIT = re.compile(rf"\b(?:half\s+(?:a|of\s+a)|a\s+half|pół)(?=\s+{_UNIT_WORD}\b)", re.I)
_DIGIT_AND_HALF = re.compile(r"(\d+)\s*(?:½|\s1/2\b|\s+and\s+a\s+half\b|\s+i\s+pół\b)", re.I)
_LONE_HALF = re.compile(r"(?<![\d/])(?:½|1/2\b)")
_MARKDOWN = re.compile(r"[*_`~]+")


def _word_value(match: re.Match[str]) -> str:
    if match["tens"]:
        value = _TENS[match["tens"].lower()] + _ONES.get((match["tens_one"] or "").lower(), 0)
    else:
        value = (_ONES | _TEENS)[match["small"].lower()]
    return f"{value}.5" if match["half"] else str(value)


def _plain(text: str) -> str:
    """``text`` without Markdown marks and with number words and halves written as digits."""
    text = _MARKDOWN.sub("", text).replace("\u00a0", " ")
    text = _WORD_NUMBER.sub(_word_value, text)  # before the halves: "four and a half units"
    text = _DIGIT_AND_HALF.sub(r"\1.5", text)
    text = _LONE_HALF.sub("0.5", text)
    return _HALF_UNIT.sub("0.5", text)


# 1. A number straight before a unit. "10 g per unit" is a setting, "4 units" a dose.
_PER = r"(?:/|\s+per\s+|\s+na\s+)"
_SETTING_UNIT = rf"(?:g|gr|grams?|gram\w*|mg\s*/\s*dl|mmol\s*/\s*l)\s*{_PER}\s*{_UNIT_WORD}"
_BEFORE_SETTING_UNIT = re.compile(rf"(?<![\w.,:/])({_NUMBER})\s*{_SETTING_UNIT}\b", re.I)
_BEFORE_UNIT = re.compile(rf"(?<![\w.,:/])({_NUMBER})[\s-]*{_UNIT_WORD}\b", re.I)
_AFTER_UNIT = re.compile(rf"\b(?:units?|jednostki|jednostek)\s*[:=]\s*({_NUMBER})", re.I)
# The first number of a range: "8-9 units", "between 8 and 9 units", "od 8 do 9 jednostek".
_RANGE_START = re.compile(
    rf"(?<![\w.,:/])({_NUMBER})\s*(?:-|–|—|to|or|and|do|lub|i|albo)\s*{_NUMBER}[\s-]*{_UNIT_WORD}\b",
    re.I,
)
# 2. "1 unit per 12 g" (the 1 is not a dose), "1:12" written as a ratio.
_PER_GRAMS = re.compile(
    rf"\b{_UNIT_WORD}\s+(?:per|na|for\s+every|covers)\s+({_NUMBER})\s*g\b", re.I
)
_ONE_UNIT_PER = re.compile(
    rf"\s*{_UNIT_WORD}\s+(?:per|na|for\s+every|covers)\s+{_NUMBER}\s*g\b", re.I
)
_RATIO = re.compile(rf"(?<![\d:])1\s*:\s*({_NUMBER})\b(?!\s*(?:am|pm)\b)", re.IGNORECASE)
# The number must stand alone, not be part of a clock time such as 00:00 (never a dose).
_ALONE = r"(?<![\d:.,])"
_END = r"(?!\d|[.,]\d|\s*:)"
# 3. A setting named, then its value: "ICR of 10", "sensitivity factor is 45", "przelicznik: 10".
_SETTING_WORD = (
    r"(?:ICR|ISF|carb(?:ohydrate)?s?\s+ratio|insulin[- ]to[- ]carb|sensitivity(?:\s+factor)?"
    r"|correction\s+factor|przelicznik\w*|wrażliwoś\w+|współczynnik\w*(?:\s+(?:korekty|wrażliwości))?)"
)
_AFTER_SETTING = re.compile(rf"\b{_SETTING_WORD}\b[^.\d\n]{{0,30}}?{_ALONE}({_NUMBER}){_END}", re.I)
# 4. A dose named, then its value: "dose of 3.5", "bolus is 4", "take 7". Skips amounts of
# carbs, glucose, time and percentages, which are not doses.
_DOSE_WORD = (
    r"(?:doses?|bolus\w*|inject(?:ion)?|insulin\w*|correction|basal|take"
    r"|dawk\w*|zastrzyk\w*|wstrzykn\w*|podaj\w*|weź|korekt\w*|baz[aęy])"
)
_AFTER_DOSE = re.compile(rf"\b{_DOSE_WORD}\b[^.\d\n]{{0,30}}?{_ALONE}({_NUMBER}){_END}", re.I)
_NOT_A_DOSE_UNIT = re.compile(
    r"\s*(?:g\b|gr\b|grams?\b|gram\w*|carbs?\b|węglowodan\w*|mg\b|mmol\b|hours?\b|hrs?\b|h\b"
    r"|godz\w*|minutes?\b|mins?\b|minut\w*|days?\b|dni\b|dnia\b|weeks?\b|tygodni\w*|%|am\b|pm\b"
    r"|(?:glucose\s+|dextrose\s+)?tablets?\b|tablet\w*|times\b|razy\b|:\d)",
    re.IGNORECASE,
)
# 5. Words that make a number of units a limit instead of a dose.
_LIMIT_BEFORE = re.compile(r"\b(?:max\w*|maks\w*|limit\w*|steps?|krok\w*)\b[^.\n]{0,40}$", re.I)


class NumberKind(StrEnum):
    DOSE = "dose"
    LIMIT = "limit"
    SETTING = "setting"


@dataclass(frozen=True, slots=True)
class FoundNumber:
    """A number used as a dose or setting, as a value and as written in the plain text."""

    value: Decimal
    raw: str
    kind: NumberKind


class CheckResult(BaseModel):
    ok: bool
    unverified: tuple[str, ...] = ()


def _decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", "."))
    except InvalidOperation:
        return None


def dose_numbers(text: str) -> list[FoundNumber]:
    """The numbers in ``text`` that are used as a dose or a setting, in the order they appear."""
    text = _plain(text)
    hits: dict[int, FoundNumber] = {}
    skipped: set[int] = set()

    def add(match: re.Match[str], kind: NumberKind) -> None:
        position, raw = match.start(1), match.group(1)
        value = _decimal(raw)
        if value is None or position in hits or position in skipped:
            return
        if kind is NumberKind.DOSE and _LIMIT_BEFORE.search(text[:position]):
            kind = NumberKind.LIMIT
        hits[position] = FoundNumber(value, raw, kind)

    for pattern in (_BEFORE_SETTING_UNIT, _PER_GRAMS, _RATIO, _AFTER_SETTING):
        for m in pattern.finditer(text):
            add(m, NumberKind.SETTING)
    for m in re.finditer(rf"(?<![\w.,:/])(1){_END}", text):
        if _ONE_UNIT_PER.match(text, m.end(1)):
            skipped.add(m.start(1))  # "1 unit per 12 g" is a ratio, checked by its 12
    for pattern in (_RANGE_START, _BEFORE_UNIT, _AFTER_UNIT):
        for m in pattern.finditer(text):
            add(m, NumberKind.DOSE)
    for m in _AFTER_DOSE.finditer(text):
        if not _NOT_A_DOSE_UNIT.match(text, m.end(1)):
            add(m, NumberKind.DOSE)
    return [hits[position] for position in sorted(hits)]


def check_reply(text: str, allowed: Allowed) -> CheckResult:
    """Pass when every dose, limit and setting number in ``text`` matches its kind of field."""
    by_kind = {
        NumberKind.DOSE: allowed.doses,
        NumberKind.LIMIT: allowed.limits | allowed.doses,
        NumberKind.SETTING: allowed.settings,
    }
    normalised = {kind: {v.normalize() for v in values} for kind, values in by_kind.items()}
    bad = tuple(
        found.raw
        for found in dose_numbers(text)
        if found.value.normalize() not in normalised[found.kind]
    )
    return CheckResult(ok=not bad, unverified=bad)


# ---------------------------------------------------------------- what the user typed

_ANY_NUMBER = re.compile(rf"(?<![\w.,:/])({_NUMBER})(?!\d|[.,]\d|:)")
_NOT_CARBS = re.compile(
    rf"[\s-]*(?:{_UNIT_WORD}\b|mg\b|mmol\b|hours?\b|hrs?\b|h\b|godz\w*|minutes?\b|mins?\b"
    r"|minut\w*|days?\b|dni\b|weeks?\b|tygodni\w*|%|am\b|pm\b)",
    re.IGNORECASE,
)


def stated_carbs(text: str) -> set[Decimal]:
    """The numbers in a user's message that can be grams of carbs.

    Numbers with another unit (insulin, glucose, time) are left out. The calculator accepts
    only these, so a model cannot guess the carbs of a food (ADR 0021).
    """
    plain = _plain(text)
    return {
        value.normalize()
        for m in _ANY_NUMBER.finditer(plain)
        if not _NOT_CARBS.match(plain, m.end(1)) and (value := _decimal(m.group(1))) is not None
    }
