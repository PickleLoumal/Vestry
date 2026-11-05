---
name: installment-plans
display_name: Installment plans
domain: personal_finance
version: "3"
priority: 95
description: "Intake and proposal contract for credit-card and merchant installment plans: manual plan creation vs statement-level conversion, required commercial fields, confirmed contract terms, bank-preset tenors, and focused field collection and installment.create submission."
when_to_use: "Use only to create an installment plan or convert a statement to installments. Existing-plan inventory, remaining principal/fees and payment coverage use ledger read tools."
allowed_tools:
  - Skill
  - ask_user_question
  - vql_propose
aliases:
  - installments
  - installment
---

# Installment plans

Create an installment plan through VQL `installment.create`. Recognize a staged
payment setup from the user's financial context, including `分期`, `分期付款`
and a likely typo such as `installation`.

## Intake and submission

Use the user's stated terms, resolved mentions and previously confirmed choices.
Collect missing required fields with `ask_user_question`, one decision per
question. Currency, frequency, first due date, category and tags come from those
confirmed terms. Ask again only when the user changes a value or supplies
conflicting information.

For a missing `name`, offer 2–4 titles based on the product, merchant or purpose;
the UI also accepts custom input. Supported payment counts are **3 / 6 / 12 / 24**.
Vestry derives `next_due_date` from the first-due anchor and paid installments.

Once the contract is complete, load `vql_propose` with
`tool_search(exact="vql_propose")` when needed and submit
`domain="installment"`, `action="create"` with its typed `parameters`. The card
presents the plan details; follow it with a brief status from the tool result.

## Intent classification

Distinguish **manual plan creation** from **statement-level conversion**:

- **Manual plan creation** — the user is recording a purchase or contract that is repaid in installments (merchant plan, card purchase installment, personal contract).
- **Statement-level conversion** — use the create lifecycle. Use `amount_basis=principal_total` and `amount` for the existing principal. Set `exclude_from_budget=true` and `exclude_from_ei=true` when the original purchase is already recorded. `start_date` is always the first contractual due date; add `first_payment_date` only when payment 1 should be posted atomically during creation.

## Required fields (manual setup)

Manual setup needs all of the following before any proposal:

- `name`
- `amount_basis`: exactly one of `repayment_total`, `repayment_per_period`, `principal_total`, or `principal_per_period`
- `amount`, interpreted only according to `amount_basis`
- `currency`
- `frequency`
- `installments_total`
- `fee_basis`: `none`, `total`, or `per_period`
- `fee_amount` when `fee_basis` is `total` or `per_period`
- first contractual due date as `start_date`
- `account_id`
- `category_id`
- `tags`

## Field semantics and arithmetic

- `repayment_total` means the user's amount already includes every installment fee. Subtract the derived total fee to obtain principal.
- `repayment_per_period` means the user's amount is one ordinary cash payment including its fee. Multiply it by the tenor to obtain total repayment, then subtract total fees for principal.
- `principal_total` means the user's amount is total principal before fees. Add `fee_total` or `installments_total * fee_per_period` to obtain total repayment.
- `principal_per_period` means the user's amount is principal in one ordinary period. Multiply it by the tenor, then add either the total fee or the per-period fee across the tenor.
- `fee_basis` chooses exactly one fee source of truth. `total` means `fee_amount` is the full contractual fee and the final period may absorb its minor-unit remainder; `per_period` means total fee is exactly `fee_amount * installments_total`; `none` means there is no fee.
- `regular_payment_amount` is optional. Send it only when the user explicitly supplied an ordinary cash payment amount; Vestry checks its consistency against the amount and fee contract.
- Vestry derives canonical principal, total fee, total repayment, and the ordinary cash payment. The final period absorbs only the minor-unit rounding remainder.
- Use the first contractual due date for `start_date`. When only a purchase or signing date is supplied, ask for the first due date.
- When a source transaction or statement conversion already represents the purchase, Vestry enforces `exclude_from_budget=true` and `exclude_from_ei=true` for later principal payments to prevent double counting. An unlinked manual plan keeps scheduled payments in budget and expense/income reporting. Finance fees remain separately recognized expenses.
- `auto_post=true` makes every due period eligible for Vestry's recurring background posting lifecycle. Vestry runs this posting automatically.
