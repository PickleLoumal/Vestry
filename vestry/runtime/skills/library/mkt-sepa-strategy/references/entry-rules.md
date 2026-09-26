# Pivot and breakout assessment

This reference defines measurable setup levels. It does not place an order or
recommend entry.

## Candidate pivot

A pivot is a declared resistance or consolidation high derived from a named
window and pattern segmentation. Record:

- pivot price and source window;
- current distance from pivot;
- invalidation or structural stop candidate;
- volume relative to a declared average when volume is available;
- next known earnings date from a dated public source; and
- any gap or session discontinuity.

A crossover alone does not establish demand, institutional activity, or future
success.

## Structured calculations

Use `analysis_exec` for:

```text
distance_from_pivot = current_price / pivot_price - 1
relative_volume = event_volume / comparable_average_volume
risk_per_share = abs(entry_scenario - stop_scenario)
reward_risk = abs(target_scenario - entry_scenario) / risk_per_share
```

Pass current-turn `{name, selection, evidence_ref}` inputs and read them from
`$VESTRY_DATA_DIR`. Publish each diagnostic with `$VESTRY_RESULTS_PATH`,
including currency, unit, precision, rounding, observation window, and scenario
scope.

Thresholds such as a maximum distance above pivot or a minimum relative volume
are framework assumptions. State them rather than embedding them as product
truth. If volume or event timing is unavailable, mark the corresponding
criterion unavailable.

## Output

Report pivot derivation, current relationship, volume evidence, invalidation
scenario, known event timing, and pass/fail/unavailable criteria. Do not
translate the assessment into an executable trade.
