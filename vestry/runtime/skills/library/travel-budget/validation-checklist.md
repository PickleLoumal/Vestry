# Travel Validation Checklist

Before final response, verify every applicable item.

## Tool evidence

- Destination research was attempted or browsing refusal is stated.
- Search failures are disclosed with **no sources** / incomplete evidence wording.
- At least one budget was produced by `travel_budget_builder`.
- Multi-option advice used `travel_scenario_compare`.
- Affordability claims are tied to posture or cashflow tools, not generic heuristics.
- Any recommended spend cap is a tool-produced fact and cited with `[ref:...]`.
- Recovery statements came from `travel_recovery_plan` or are labeled uncomputed.
- FX conversion is explicit when trip and ledger currencies differ.

## Answer quality

- The answer gives a go/modify/delay recommendation.
- The user receives at least one cheaper viable alternative unless the request explicitly asks for only one scenario.
- The answer identifies the dominant risk driver.
- The answer includes a concrete booking rule or do-not-book line.
- The answer includes a post-trip recovery rule.
- The answer is in the user's language when the user wrote in a non-English language.

## Forbidden outputs

- “High risk, postpone” with no cheaper alternative.
- Listing ledger facts without a travel budget.
- Giving travel-cost claims after search returned no sources.
- Saying “recovery takes multiple months” without `travel_recovery_plan` or a clear missing-data caveat.
- Inventing flights, hotel rates, daily costs, FX rates, debt APR, income, or savings capacity.
- Using literature or destination reputation as proof of a specific budget number.
- Mixing raw numbers and `[ref:...]` for the same tool metric.
- Reusing the wrong fact id for a scenario or candidate amount.

## Failure response

If the workflow cannot complete, do not pretend the recommendation is complete. Say:

1. Which step failed or which input is missing.
2. What conclusion can still be supported.
3. The next concrete action: ask a question, rerun search with narrower terms, provide booking prices, or test another budget candidate.
