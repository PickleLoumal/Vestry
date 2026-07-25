# Workflow

## 1. Frame the user question

Normalize the request into one or more explicit targets:

- `amount_due_now`
- `overdue_amount`
- `minimum_due`
- `next_statement_forecast`
- `current_account_balance`
- `payment_recommendation`

Do not continue while the implementation is answering a different target than the user asked.

## 2. Capture the source-of-truth state

Read the actual payload or rows that back the screen. For every relevant statement capture:

```text
statement_id
cycle_start_date / closing_date / manual_close_date / due_date
is_open / persisted status / source / is_confirmed
previous_balance / new_charges / statement_credits / statement_balance
paid_amount / cash_paid_amount / remaining_due / minimum_payment_due
carry_forward_disabled
reminder or disposition fields, if any
as_of date and currency
```

Never infer this matrix from a screenshot when local payload or database evidence is available.

## 3. Classify each statement on every axis

Use [domain-model.md](domain-model.md). Produce a small state matrix before forming a fix. Explicitly identify whether the amount is forecast, finalized obligation, or historical display.

## 4. Trace the complete consumer chain

Trace both display and chat paths:

```text
transactions/journal
  -> statement draft calculation
  -> statement repository/materialization
  -> read service or payment service
  -> API/tool handler
  -> fact extractor and chat evidence
  -> AI wording or account UI
```

For chat, verify the active transport and history hydration path as required by `vestry-workflow`.

## 5. State competing hypotheses

Generate at least three falsifiable hypotheses. Typical examples:

- wrong statement selected;
- correct row but wrong payment basis;
- forecast mislabeled as due;
- reminder predicate overloaded lifecycle state;
- facts correct but AI guidance ambiguous;
- stale/superseded projections leaked around the repository boundary.

Test each at the boundary where predictions diverge.

## 6. Audit the proposed rule with a truth table

Before editing, write a table covering at least:

```text
cycle_state | remaining | due_relation | carry | disposition | expected reminder
```

Reject rules phrased only as `if status == ...` unless the status is proven to encode every required axis.

## 7. Choose the owning layer

- Put equations and state transitions in the domain/service layer.
- Put persistence and authoritative projection assembly in the repository/application boundary.
- Put reminder eligibility in one deterministic policy function reused by API and tools.
- Put field descriptions and wording constraints in tool specifications.
- Put display-only formatting in the frontend.

Do not reproduce the same financial predicate independently in Python, TypeScript, and prompt prose.

## 8. Design the smallest coherent change

A coherent change should usually include:

- a named domain projection or policy;
- explicit fields for suppression/disposition if needed;
- one authoritative remaining-due basis;
- tool facts that preserve forecast-versus-obligation labels;
- UI copy consistent with those labels;
- migration/API regeneration only if the contract changes.

## 9. Write regression tests before implementation

Use the scenario matrix in [validation-checklist.md](validation-checklist.md). The primary regression must reproduce the multi-statement account state, not only a helper predicate.

## 10. Re-run the original evidence path

Verify the raw rows, service payload, tool facts, AI answer contract, and UI independently. A passing unit test is insufficient if another consumer still uses an ad hoc projection.
