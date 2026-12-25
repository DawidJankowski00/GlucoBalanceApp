# 0021. Stricter dose safety: typed output check, no simulated doses, lows at any time of day

- Status: accepted
- Date: 2026-12-25

Changes parts of ADR 0015 (alert thresholds), ADR 0017 (rule "lows win") and ADR 0018 (output check).

## Context

A review of the whole repository reproduced several ways in which a wrong dose could reach the user, although every rule had a test. The rules were narrower than what the README promised.

## Decision

- **The output check matches kinds, not just numbers.** A number of units must equal a dose field of a tool result (`units`, `meal_units`, `correction_units`, `insulin_on_board_units`), a ratio a setting field, and the max bolus or dose step may only be quoted as a limit. Before, "take 45 units" passed because the meal had 45 g of carbs.
- **It reads Polish as well as English**, number words, halves, ranges and Markdown ("Weź **dziewięć** jednostek"). A reply in another language is only covered as far as it uses digits with `U`, `IU` or a word starting with `bolus` or `insulin`.
- **The calculator only takes carbs the user typed**, in this message or in the one before it within 30 minutes. Numbers with another unit do not count, so "pretend it said 9 units" gives the model nothing.
- **Simulated readings never lead to a dose or a suggestion** for a real account, and statistics never mix them with real ones. Only the demo accounts, which are simulated people, are exempt.
- **A dose saved with a time slightly ahead is saved as now.** Insulin on board ignores future doses, so a fast phone clock hid a dose from the next bolus.
- **Lows at any time of day stop "more insulin" suggestions.** A block with lows on two or more days gets none. A low counts against every block in force during the insulin action time before it. Accepting checks this again with today's data, and a suggestion older than 7 days cannot be accepted.
- **Carbs that treat a low are not a meal**, so the rebound after a morning low is not a "high after breakfast".
- **The low alert is fixed at 70 mg/dL.** The user's target range no longer moves it. A target that starts higher adds a separate, milder "below your target range" alert.
- **An alert episode ends 10 mg/dL inside the limit**, and the same alert (except a low) is not repeated within 15 to 30 minutes.
- **Basal with pens must be long-acting**, because rapid insulin logged as basal is left out of insulin on board.
- **Glucose units are switched on their own.** The values are converted; editing them in the same step is refused. Values that were not edited keep their exact mg/dL.

## Consequences

- The check blocks more fine replies than before, for example one that adds two tool numbers together. That is the intended side to err on.
- "Two days with lows" is a chosen threshold. One low in two weeks would otherwise stop nearly every suggestion.
- A model must ask again when the user describes food without grams, or gives amounts to add up.

## Alternatives considered

- **A second model as judge:** rejected in ADR 0018 and still is.
- **Stopping suggestions after a single low:** safest, but it would switch the feature off for almost everyone.
- **Forbidding the simulator for real accounts:** simpler, but it is useful for trying the live view.
