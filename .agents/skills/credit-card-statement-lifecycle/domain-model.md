# Domain model

## Independent state axes

Do not compress these into one overloaded `status` value.

| Axis | Typical values | Answers |
| --- | --- | --- |
| Cycle state | `open`, `naturally_closed`, `manually_closed` | Can new activity still belong to this billing cycle? |
| Obligation state | `forecast`, `unpaid`, `partially_paid`, `paid`, `overpaid`, `waived`, `disputed` | Does a payable amount remain? |
| Carry policy | `enabled`, `disabled` | Does the signed remainder seed the next cycle? |
| Payment attribution | `cash_date_owned`, `effective_fifo_allocated` | Which payments count against this statement for this consumer? |
| Reminder state | `not_eligible`, `upcoming`, `overdue`, `suppressed`, `resolved` | Should this obligation produce a reminder? |
| Presentation state | `forecast`, `due`, `minimum_due`, `overdue`, `historical` | What may the UI or AI call the amount? |

Closing a cycle answers only the first axis. It does not answer the other five.

## Amount vocabulary

- `previous_balance`: signed balance entering the cycle. It is an input, not automatically the current amount due.
- `new_charges`: purchases/fees assigned to the cycle.
- `statement_credits`: non-cash credits assigned to the cycle.
- `statement_balance`: gross balance crystallized or projected for the cycle.
- `cash_paid_amount`: cash whose transaction date is owned by this cycle in Vestry's current model.
- `paid_amount`: effective payment allocated to the statement, including later cash applied FIFO in the current draft builder.
- `remaining_due`: a derived value whose payment basis must be declared.
- `minimum_payment_due`: issuer-derived minimum when known; never invent an issuer formula.
- `current_balance`: account-level position. Do not substitute it for a statement amount.

Current Vestry draft equations, simplified:

```text
billed_balance = previous_balance + new_charges
credited_balance = billed_balance - statement_credits
statement_balance = max(credited_balance, 0)
signed_remainder = credited_balance - cash_payments
next_previous_balance = 0 if carry is disabled else signed_remainder
```

Two legitimate remaining-due projections may exist:

```text
cash_view_remaining = max(statement_balance - cash_paid_amount, 0)
settlement_view_remaining = max(statement_balance - effective_paid_amount, 0)
```

Never choose between them by convenience. Use the cash view for date-owned audit presentation only when that is the declared contract. Use the effective settlement view for preventing duplicate payment/reminder obligations when later payments have been allocated to earlier debt.

## Lifecycle invariants

### Open cycle

- The amount is a forecast and may change with new activity, credits, payments, reconciliation, or schedule changes.
- It is not a finalized periodic statement.
- It must not be called overdue.
- It may be shown as `next statement forecast`, but must not be merged with a prior closed obligation.

### Naturally closed cycle

- The statement balance is finalized for the cycle.
- Closing normally begins the grace period before the payment due date; it does not end the obligation.
- Before the due date, a positive remaining amount is unpaid/upcoming.
- After the due date, a positive remaining amount is overdue.
- Once the applicable remaining amount is within currency tolerance, it is resolved/paid and leaves reminders.

### Manually closed cycle

- In current Vestry code, manual close changes the effective boundary for activity allocation and opens the next cycle.
- It does not record cash or waive debt.
- Vestry's user-facing manual-close command is an explicit compound action: it also persists `reminder_disposition=user_suppressed` with `manual_close` as a suppression source.
- Restoring manual close removes only that source; another active source such as disabled carry-forward keeps reminders suppressed.

### Carry-forward disabled

- Stops the signed remainder from becoming the next cycle's `previous_balance`.
- Does not mutate the source statement balance or record settlement.
- Prevents double-counting in the next forecast, but does not by itself decide whether the source obligation remains actionable.
- Vestry's user-facing disable-carry command is an explicit compound action: it also persists `reminder_disposition=user_suppressed` with `carry_forward_disabled` as a suppression source.
- Restoring carry-forward removes only that source; another active source such as manual close keeps reminders suppressed.

## Reminder eligibility

Default professional rule:

```text
eligible =
  obligation_is_finalized
  and remaining_due > currency_tolerance
  and disposition not in {paid, waived, externally_settled, not_actionable}
  and reminder_suppressed is false

overdue = eligible and as_of > due_date
upcoming = eligible and as_of <= due_date <= horizon_date
```

Open forecasts belong in a forecast surface, not this predicate.

## Anti-double-count rule

When an older closed statement is carried into a newer open cycle, never advise paying both the old remaining obligation and the full open forecast as if they were independent amounts. Present:

- the finalized amount currently due; and
- the open-cycle forecast, explicitly noting whether it contains carried debt.

If carry is disabled, the next forecast should not include the old signed remainder, but the old obligation remains governed by its own disposition.
