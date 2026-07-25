---
name: credit-card-statement-lifecycle
description: Review and design Vestry credit-card statement behavior with strict separation of billing-cycle state, payment obligation, carry-forward policy, payment attribution, reminder eligibility, and AI wording. Use for bugs or changes involving statement balance, previous balance, new charges, remaining due, minimum due, open/closed/paid/overdue states, manual close, carry forward, card payments, upcoming-payment tools, reminder suppression, statement UI, or chat answers about card bills.
---

# Credit-card statement lifecycle

Treat this as a financial state-machine review, not a field-mapping task. Establish the obligation semantics before changing queries, prompts, UI labels, or status filters.

## Required reading

Read these companion files completely before acting:

- [domain-model.md](domain-model.md): canonical concepts, equations, and non-equivalences.
- [workflow.md](workflow.md): evidence-first diagnosis and change workflow.
- [code-map.md](code-map.md): Vestry ownership boundaries and known semantic hazards.
- [validation-checklist.md](validation-checklist.md): mandatory scenario matrix and test seams.
- [output-contract.md](output-contract.md): review and implementation handoff format.
- [evidence.md](evidence.md): internal source anchors and external domain evidence.

The `Skill` tool provides the base directory. Resolve every companion path from that directory. Do not assume companion text was injected automatically.

## Hard constraints

1. Separate these axes in reasoning and code:
   - billing-cycle state;
   - obligation/payment state;
   - carry-forward policy;
   - payment-attribution basis;
   - reminder policy;
   - presentation wording.
2. Never infer that `closed` means `paid`, resolved, waived, or reminder-suppressed.
3. Never infer that `carry_forward_disabled` extinguishes the source statement's unpaid obligation.
4. Never infer that manual close records a payment. In Vestry it changes the effective cycle boundary and transaction allocation.
5. Never present an open-cycle forecast as a finalized amount due or as overdue.
6. Never mix `paid_amount` and `cash_paid_amount` without naming the intended attribution rule and proving it at every consumer.
7. Do not fix a deterministic data error with prompt text alone. Tool instructions may constrain wording, but reminder eligibility and amount selection must be deterministic domain logic.
8. Do not overload a lifecycle field to suppress reminders. Require an explicit, auditable reminder/disposition contract when suppression is the intended product action.
9. Do not modify business code during a review-only request. Lead with findings and wait for implementation authority.

## Review gates

Reject a proposed change until it answers all of the following:

- Which user question is being answered: current balance, open-cycle forecast, finalized statement balance, remaining amount due, minimum due, or overdue amount?
- Which statement row owns that answer, and why?
- Is the row open, naturally closed, manually closed, paid, partially paid, disputed, waived, or explicitly suppressed?
- Which payment basis determines settlement?
- Can the rule double-count carried debt across an older closed statement and a newer open forecast?
- Is the result consistent across repository payload, read service, tool facts, chat evidence, and account UI?
- Is there a regression test at the seam that reproduced the user-visible error?

## Product override rule

Vestry may intentionally diverge from issuer conventions, but the divergence must be explicit. If a product action should both change carry behavior and stop reminders, model it as a documented compound action or a separate disposition such as `reminder_suppressed`, `waived`, `externally_settled`, or `not_actionable`. Preserve who changed it, when, and why. Do not silently redefine `closed` or `carry_forward_disabled`.

## Completion standard

Conclude with one verdict: `sound`, `conditionally sound`, or `unsound`. A sound change preserves the domain invariants, uses one authoritative projection, distinguishes forecast from obligation, and passes the scenario matrix in [validation-checklist.md](validation-checklist.md).
