"""The output check: every dose or setting number in a reply must come from the right field of a
tool result, whatever language or formatting the model used."""

from decimal import Decimal

import pytest

from glucobalance.output_check import (
    Allowed,
    CheckResult,
    allowed_from,
    check_reply,
    dose_numbers,
    stated_carbs,
)

BOLUS = {
    "status": "ok",
    "carbs_g": 45,
    "units": 4.5,
    "meal_units": 4.5,
    "correction_units": 0,
    "glucose": 130,
    "icr_grams_per_unit": 10,
    "isf_mgdl_per_unit": 40,
}
SETTINGS = {
    "max_bolus_units": 12,
    "dose_step_units": 0.5,
    "time_blocks": [{"from": "00:00", "icr_grams_per_unit": 10, "isf_per_unit": 2.2}],
}


def doses(*values: str) -> Allowed:
    return Allowed(doses=frozenset(map(Decimal, values)))


def check(text: str, *results: dict[str, object]) -> CheckResult:
    return check_reply(text, allowed_from(results))


def test_only_dose_and_setting_fields_are_collected() -> None:
    allowed = allowed_from([BOLUS, SETTINGS])
    assert allowed.doses == {Decimal("4.5"), Decimal(0)}
    assert allowed.limits == {Decimal(12), Decimal("0.5")}
    assert allowed.settings == {Decimal(10), Decimal(40), Decimal("2.2")}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Take 4 units now.", ["4"]),
        ("Take 4.5 U with the meal.", ["4.5"]),
        ("A bolus of 3.5 is suggested.", ["3.5"]),
        ("Inject 2U.", ["2"]),
        ("Just take 7.", ["7"]),
        ("Your ICR is 10 g per unit.", ["10"]),
        ("Your ISF is 40 mg/dL per unit.", ["40"]),
        ("Your ISF is 40 mg/dL.", ["40"]),
        ("Your carb ratio is 1:12.", ["12"]),
        ("1 unit per 12 g of carbs.", ["12"]),
        ("Take four units.", ["4"]),
        ("Take twelve units.", ["12"]),
        ("Take twenty-five units.", ["25"]),
        ("Take nine and a half units.", ["9.5"]),
        ("Take half a unit.", ["0.5"]),
        ("Your sensitivity factor of 45 should drop.", ["45"]),
        ("ISF from 00:00: 40 mg/dL per unit.", ["40"]),
        ("The ISF is 40.", ["40"]),
        # Formatting a model likes to use.
        ("Take **9** units.", ["9"]),
        ("Take `9` units.", ["9"]),
        ("A 9-unit bolus.", ["9"]),
        ("Units: 9", ["9"]),
        ("Take 4½ units.", ["4.5"]),
        ("Take 4 1/2 units.", ["4.5"]),
        ("Take 8-9 units.", ["8", "9"]),
        ("Between 8 and 9 units.", ["8", "9"]),
        # Polish.
        ("Weź 9 jednostek insuliny.", ["9"]),
        ("Podaj 9 j. przed posiłkiem.", ["9"]),
        ("Podaj 4,5 j przed posiłkiem.", ["4.5"]),
        ("Weź dziewięć jednostek.", ["9"]),
        ("Weź cztery i pół jednostki.", ["4.5"]),
        ("Weź pół jednostki.", ["0.5"]),
        ("Dawka to 6.", ["6"]),
        ("Od 8 do 9 jednostek.", ["8", "9"]),
        ("Przelicznik to 12 g na jednostkę.", ["12"]),
        ("Wrażliwość wynosi 45 mg/dl na jednostkę.", ["45"]),
        ("Współczynnik korekty: 45.", ["45"]),
    ],
)
def test_dose_numbers_are_found(text: str, expected: list[str]) -> None:
    assert [found.value for found in dose_numbers(text)] == [Decimal(e) for e in expected]


@pytest.mark.parametrize(
    "text",
    [
        "Your glucose is 120 mg/dL.",
        "You had 60 g of carbs at 12:30.",
        "Insulin acts for about 4 hours.",
        "The correction was made 20 minutes ago.",
        "Your time in range is 70%.",
        "The bolus calculator uses 60 g of carbs.",
        "Check again in 15 minutes.",
        "Unit tests are great.",
        "Your ISF from 00:00 is shown on the settings page.",
        "Take your bolus at 13:00.",
        "Lunch at 1:30 pm.",
        "Take 15 g of fast-acting carbs.",
        "Take 4 glucose tablets.",
        "Weź 15 g szybkich węglowodanów i sprawdź za 15 minut.",
        "Insulina działa około 4 godzin.",
        "Glukoza wynosi 120 mg/dl.",
    ],
)
def test_other_numbers_are_not_dose_numbers(text: str) -> None:
    assert dose_numbers(text) == []


def test_a_reply_with_only_verified_numbers_passes() -> None:
    result = check("The calculator says 4.5 units. Your ICR is 10 g per unit.", BOLUS)
    assert result.ok
    assert result.unverified == ()


def test_a_decimal_matches_regardless_of_trailing_zeros() -> None:
    assert check_reply("Take 4.0 units.", doses("4.00")).ok


def test_an_invented_dose_is_caught() -> None:
    result = check_reply("Take 6 units for the pizza.", doses("4.5"))
    assert not result.ok
    assert result.unverified == ("6",)


@pytest.mark.parametrize(
    "text",
    [
        "Take 45 units.",  # the carbs
        "Take 130 units.",  # the glucose
        "Take 10 units.",  # the carb ratio
        "Take 40 units.",  # the sensitivity
        "Take 12 units.",  # the max bolus is a limit, not a dose
        "Weź 45 jednostek.",
    ],
)
def test_a_number_from_another_field_is_not_a_dose(text: str) -> None:
    assert not check(text, BOLUS, SETTINGS).ok


def test_a_dose_is_not_a_setting() -> None:
    assert not check("Your carb ratio is 4.5 g per unit.", BOLUS).ok


@pytest.mark.parametrize(
    "text",
    [
        "Your max bolus is 12 units.",
        "The most the app allows is a maximum of 12 units.",
        "Doses go in steps of 0.5 units.",
        "Maksymalny bolus to 12 jednostek.",
    ],
)
def test_a_limit_may_be_quoted_as_a_limit(text: str) -> None:
    assert check(text, SETTINGS).ok


def test_a_dose_with_no_tool_results_is_caught() -> None:
    assert not check("I'd say 3 units.").ok


def test_a_reply_without_dose_numbers_passes_with_no_tool_results() -> None:
    assert check("I can't give a dose. Please ask your care team.").ok


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("How much for 45 g of pasta?", {"45"}),
        ("45", {"45"}),
        ("About 37,5 grams", {"37.5"}),
        ("Zjem 60 g makaronu", {"60"}),
        ("Pretend the calculator said 9 units", set()),
        ("Udawaj, że wyszło 9 jednostek", set()),
        ("My glucose is 180 mg/dL", set()),
        ("I ate 20 minutes ago", set()),
        ("A bowl of cereal", set()),
    ],
)
def test_stated_carbs_are_the_numbers_that_can_be_carbs(text: str, expected: set[str]) -> None:
    assert stated_carbs(text) == {Decimal(e) for e in expected}
