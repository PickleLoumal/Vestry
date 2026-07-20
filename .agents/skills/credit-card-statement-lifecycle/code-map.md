# Vestry code map and hazards

## Ownership map

| Concern | Current owner | Review focus |
| --- | --- | --- |
| Cycle generation and statement equations | `vestry/ledger/services/credit_card_statements.py` | Draft equations, carry boundary, FIFO effective payment allocation |
| Lifecycle/reminder projection | `vestry/ledger/services/credit_card_statement_projection.py` | Cycle/obligation classification, effective-settlement remaining due, reminder eligibility |
| Statement persistence and timeline | `vestry/ledger/repositories/credit_card_statement.py` | Materialization, stale projections, `is_open`, status, serialization |
| Payment execution and response | `vestry/application/services/credit_card_payment.py` | Payment basis, remaining due, post-payment status |
| Chat/API read projections | `vestry/application/services/ledger_reads.py` | Statement selection, reminder eligibility, aggregation |
| Tool selection guidance | `vestry/orchestrator/tools/spec.py` | Forecast versus due wording |
| Financial fact materialization | `vestry/agents/ledger/facts.py` | Field path, calculation method, fact labels |
| Account timeline UI | `frontend/src/pages/AccountDetailPage/index.tsx` | Display status, due label, carry/manual-close affordances |

## Current semantic hazards

### Authoritative reminder projection

`CreditCardStatementRepository._statement_to_dict` applies the shared lifecycle projection after materialization and stale-projection pruning. `LedgerReadService._pending_card_statement_by_account` consumes only rows with `recommendation_allowed=true` and reminder state `upcoming` or `overdue`; it must not reimplement the predicate with raw model queries.

Required questions:

- Is oldest-actionable-only the product contract, or should all obligations be returned?
- Does a new consumer need cash-date audit remaining or effective-settlement remaining?
- Does any new fact extractor relabel an open forecast as an amount due?

### Dual payment truth

The draft builder uses `paid_amount` as effective FIFO allocation, while repository/payment payloads often serialize `cash_paid_amount` as user-visible paid/remaining. This may be intentional for audit display, but it is unsafe if reminder eligibility uses another basis without an explicit projection name.

Do not “standardize” the fields until the audit and settlement use cases are separately specified.

### Overloaded status vocabulary

The model permits `open`, `closed`, `unpaid`, `partially_paid`, `paid`, and `overdue`. Repository draft status and payment-service status do not always use identical vocabulary for the same balance state. Do not treat persisted `status` as a complete state machine until these writers are reconciled.

### Manual close is a compound product command, not settlement

`update_manual_close` persists a date boundary and synchronizes the explicit reminder disposition. Draft construction moves later charges and date-owned payments to the next cycle while effective payments may still settle older debt. The source obligation and reminder suppression remain separate fields.

### Carry disable is a compound product command, not settlement

`update_carry_forward` changes whether a signed remainder seeds the next cycle and synchronizes the explicit reminder disposition. Existing tests assert that source-statement amounts remain independently visible; suppression does not zero or waive them.

### UI can conflate forecast and due

The account page renders `statement.statement_balance` with the word `due`, including open rows. Before changing tools to match the UI, verify whether the UI label itself violates the domain distinction. Cross-surface consistency is not correctness when both surfaces share the same semantic error.

## Preferred architecture

Introduce or identify one authoritative read projection with explicit dimensions, for example:

```text
CreditCardStatementProjection
  cycle_state
  obligation_state
  payment_attribution_basis
  statement_balance
  remaining_due
  due_date
  reminder_state
  reminder_reason
```

Have account APIs and chat tools consume this projection. Keep open-cycle forecast and finalized obligations as separate collections or discriminated variants. Avoid raw model queries in presentation-oriented read services.
