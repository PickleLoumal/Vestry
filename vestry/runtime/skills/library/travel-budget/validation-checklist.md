# Travel Validation Checklist

Before final response, verify every applicable item.

## Tool evidence

- Dedicated destination-cost tools are not required; native web-search evidence or user assumptions are acceptable.
- Missing destination assumptions are disclosed with incomplete evidence wording.
- Evaluate-my-budget recommendations have a user-provided budget or range;
  recommend-a-budget requests treat the budget as the output and never ask the
  user to supply it first.
- User-provided destination assumptions include `minimum`, `economy`, and `comfortable` budget scenarios; otherwise the response stops and asks for cost assumptions.
- At least one budget was produced by `travel_budget_builder`.
- Multi-option advice used `travel_scenario_compare`.
- Affordability claims are tied to posture or cashflow tools, not generic heuristics.
- Any recommended spend cap is tool-produced evidence and rendered as its exact
  canonical display value with the chosen scenario beside it.
- Every qualitative or comparative claim uses the necessary exact current-turn
  citation evidence unless its visible values already provide complete
  support.
- Every citation or optional disambiguation alias comes from the current
  synthesis turn; no alias is reused from memory or another turn.
- Recovery statements came from `travel_recovery_plan` or are labeled uncomputed.
- FX conversion is explicit when trip and ledger currencies differ.

## Answer quality

- The answer gives a go/modify/delay recommendation.
- The answer explicitly says whether the user's stated budget is enough for the destination.
- The user receives at least one cheaper viable alternative unless the request explicitly asks for only one scenario.
- The answer identifies the dominant risk driver.
- The answer includes a concrete booking rule or do-not-book line.
- The answer includes a post-trip recovery rule.
- The answer is in the user's language when the user wrote in a non-English language.

## Forbidden outputs

- “High risk, postpone” with no cheaper alternative.
- Listing ledger facts without a travel budget.
- Giving travel-cost claims without booking prices or user-provided assumptions.
- Completing a full recommendation when destination assumptions did not include budget scenarios.
- Omitting the user's original budget from the compared scenarios.
- Saying “recovery takes multiple months” without `travel_recovery_plan` or a clear missing-data caveat.
- Inventing flights, hotel rates, daily costs, FX rates, debt APR, income, or savings capacity.
- Using literature or destination reputation as proof of a specific budget number.
- Mixing a canonical quantity with a rounded, recomputed, or placeholder
  rendering of the same tool metric.
- Reusing evidence from the wrong scenario or candidate amount.
- Citing only one side of a comparison or attaching one citation to several independent claims.
- Retrying a tool after it reports a non-retryable output/contract failure.
- Asking the user to select model-created budget bands only because the
  simulator failed.

## Failure response

If the workflow cannot complete, do not pretend the recommendation is complete. Say:

1. Which step failed or which input is missing.
2. What conclusion can still be supported.
3. The next concrete action: ask a question, provide booking prices, supply rough destination bands, or test another budget candidate.
