# Budget proposal workflow

1. Inspect `describe('budget', action='plan')` and the required read schemas.
   In one query, read `budget.definition`, `budget.definition_categories` and
   `budget.definition_tags` for the target month with an explicit `as_of` date.
   Print each table's `result_id` and the relevant row cells' `.value`.
   Use the `budget.definition` table's `result_id` as `source_result_id`.
   An explicit `no_effective_plan` result permits a first plan.
2. Apply the user's specified amounts and preserve unaffected allocations.
   Submit complete root-category and tag allocation snapshots, including
   unchanged and zero rows. Each allocation set fits within the total;
   categories and tags are two views of the same plan. For a first plan,
   use the chosen categories and leave the remaining room unallocated.
3. Submit the selected `budget.plan` command through the transport its schema
   describes. Include `scope` when the user chose this month only or from this
   month onward. The proposal card owns approval and the resulting budget state.
   A stale revision requires a fresh definition and recomputed changes.

For a requested recommendation, gather the missing decision inputs before
preparing scenarios. Read execution metrics or complete-month history as needed
for affordability, commitments and variability. Use `analysis_exec` for derived
comparisons and keep recorded spending, forecasts and chosen caps distinct.
Ask for a missing material choice using `ask_user_question` when it has finite
options. Explain the recommendation in terms of the user's objective.
