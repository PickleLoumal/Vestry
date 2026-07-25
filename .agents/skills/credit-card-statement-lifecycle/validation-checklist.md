# Validation checklist

## Mandatory scenario matrix

Test every changed policy against these cases in one currency and at least one non-HKD currency tolerance:

1. Open cycle: previous balance 282 + new charges 648 = forecast 930; prior finalized statement still has 282 due.
   - Expected: 282 is the current finalized obligation.
   - Expected: 930 is a forecast, not an additional independent amount due.
2. Naturally closed, positive remaining, before due date.
   - Expected: upcoming/unpaid reminder.
3. Naturally closed, positive remaining, after due date.
   - Expected: overdue reminder.
4. Closed and fully paid within tolerance.
   - Expected: no reminder.
5. Closed and partially paid.
   - Expected: reminder for the correct remaining basis only.
6. Open cycle with zero or credit forecast.
   - Expected: no due/overdue wording.
7. Carry forward enabled with older unpaid debt represented in the open forecast.
   - Expected: no double-counted payment recommendation.
8. Carry forward disabled while the source statement remains unpaid.
   - Expected in Vestry: source accounting obligation remains visible; next forecast excludes the carry; the compound user action persists reminder suppression.
   - Expected: restoring carry-forward restores reminders only when no other suppression source remains.
9. Manually closed statement with positive remaining.
   - Expected in Vestry: boundary changes, obligation remains unpaid, and the compound user action persists reminder suppression.
   - Expected: natural close without that disposition remains upcoming/overdue eligible.
10. Later-cycle cash effectively allocated FIFO to an earlier statement.
    - Expected: no duplicate reminder/payment request; audit display still preserves date ownership.
11. Overpayment/credit balance.
    - Expected: no overdue reminder; signed credit carry follows policy.
12. Multiple positive statement rows for one account, including stale/superseded projections.
    - Expected: authoritative rows only; selection/aggregation contract is explicit.
13. Confirmed or reconciled statement mixed with derived projections.
    - Expected: source authority and immutability rules are preserved.
14. `include_overdue=false` and a bounded horizon.
    - Expected: deterministic date filtering after eligibility classification.

## Test seams

- Domain unit tests: equations, state classification, reminder predicate, currency tolerance.
- Repository tests: materialization, stale projection pruning, natural/manual close, carry behavior, payment attribution.
- Application-service tests: multi-row account projection and horizon filtering.
- Route/tool tests: actor scope, payload discrimination, fact values and labels.
- Chat contract tests: AI cannot call a forecast overdue or recommend duplicate payment.
- Frontend tests: open forecast and finalized due obligation use distinct labels.

## Change-review checklist

- [ ] The original user-visible scenario is represented with all competing statement rows.
- [ ] Closing is not used as a synonym for resolution.
- [ ] Carry policy is not used as a hidden reminder policy.
- [ ] Manual close is not used as a hidden payment/disposition event.
- [ ] Payment basis is named and consistent for the consumer.
- [ ] Open forecast cannot enter overdue logic.
- [ ] Old debt cannot be counted both directly and through a newer forecast.
- [ ] Reminder suppression, if supported, is explicit and auditable.
- [ ] Tool facts contain the same amount and semantic label used by the answer.
- [ ] UI/API/tool consumers share one authoritative projection or prove equivalent behavior.
- [ ] The regression test fails before the fix and passes after it.
- [ ] Targeted pytest, ruff, frontend tests, and `git diff --check` are run as applicable.

## Wording checks

Use exact labels:

- `Open-cycle forecast` for a mutable open amount.
- `Statement balance` for the finalized cycle balance.
- `Remaining due` for balance after the declared payment basis.
- `Minimum due` only when issuer data/rule supports it.
- `Overdue` only for an eligible unresolved obligation after its due date.

Avoid `due` on an open forecast and avoid `previous balance` as a substitute for remaining due.
