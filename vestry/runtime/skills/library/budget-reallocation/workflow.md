# Budget proposal workflow

1. Read `vql` relation `budget.definition` for the target month with an explicit `as_of` date.
   Preserve its `scope_fingerprint` and `source_revision`. An explicit
   `no_effective_plan` result permits a first plan; it supplies no current amounts.
2. Read execution or complete-month history only for missing decision inputs.
   Use `analysis_exec` for new comparisons and proposed totals. Keep recorded
   spending separate from a forecast and from the user's chosen spending cap.
3. Apply the user's requested changes. Preserve unaffected allocations. Confirm
   only a material choice that has not already been made, using `ask_user_question`
   when it has finite options. No fixed number of tiers or questions is required.
4. For an existing plan, submit complete replacement snapshots of root-category
   and tag allocations, including unchanged and zero rows. For a first plan, use
   selected or evidence-supported categories; leave other room unallocated.
   Category and tag sums must each fit the total; they are two views of one plan.
5. Resolve VQL `budget.plan`, then supply the unchanged fingerprint and revision
   from the plan read. The existing proposal approval applies the change. If the
   revision is stale, reread the plan and recompute the requested changes.

Explain feasibility from the available commitments, income and variability.
Do not convert a category name, a short sample or a percentile into proof that
spending is fixed or cancellable. Where choices remain open, show a conditional
recommendation instead of forcing an unrelated goal-selection workflow.
