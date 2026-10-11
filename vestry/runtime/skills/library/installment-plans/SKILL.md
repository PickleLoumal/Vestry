---
name: installment-plans
display_name: Installment plans
domain: personal_finance
version: "2"
priority: 95
description: "Intake and proposal contract for credit-card and merchant installment plans: manual plan creation vs statement-level conversion, required commercial fields, strict no-defaulting policy, bank-preset tenors, and ask_user_question-gated field collection ending in exactly one propose_installment call."
when_to_use: "Use only to create an installment plan or convert a statement to installments. Existing-plan inventory, remaining principal/fees and payment coverage use ledger read tools."
allowed_tools:
  - Skill
  - ask_user_question
  - propose_installment
aliases:
  - installments
  - installment
---

# Installment plans

Operational protocol for turning an installment intent into one safe `propose_installment` proposal. Treat finance-context wording like `installment`, `分期`, `分期付款`, and likely typoed `installation` as **installment plan** intent when the user is clearly trying to set up a staged payment plan.

## Hard constraints

1. Prefer **`propose_installment`** for installment-plan setup. Never route installment plans through generic transaction or subscription proposal tools. `propose_installment` is a searchable capability: resolve its schema with `tool_search` (`exact: "propose_installment"`) — ideally early, in parallel with intake questions — and invoke it through `use_tool`.
2. **Never default `currency`, `frequency`, `start_date`, `category_id`, or `tags` in an installment proposal.** If the user has not explicitly confirmed them, keep asking; do not infer HKD/CNY/monthly/today/from context.
3. Use bank-style preset payment counts only: **3 / 6 / 12 / 24**.
4. Collect every missing intake field with **`ask_user_question`** so the answer stays in the same tool-resume flow. **Never ask any missing installment field in a plain-text chat reply**, including a supposedly free-form `name`; ask one field at a time and wait.
5. Do not ask the user for `next_due_date`; derive it deterministically from the original first-due anchor and the number of paid installments.
6. Once the required fields are complete, call `propose_installment` directly and let the proposal UI handle approval; **do not summarize or restate the plan in chat first**. Never claim the installment was prepared or recorded unless `propose_installment` actually ran.

## Intent classification

Distinguish **manual plan creation** from **statement-level conversion**:

- **Manual plan creation** — the user is recording a purchase or contract that is repaid in installments (merchant plan, card purchase installment, personal contract).
- **Statement-level conversion** — this is the same create lifecycle, not a separate settle action. Use `amount_basis=principal_total` and `amount` for the existing principal. Set `exclude_from_budget=true` and `exclude_from_ei=true` when the original purchase is already recorded. These accounting choices do not require a source classification, another principal amount, or statement notes. `start_date` is always the first contractual due date; add `first_payment_date` only when payment 1 should be posted atomically during creation.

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

If any required field is missing, collect it professionally before calling the tool.

## Field semantics and arithmetic

- `repayment_total` means the user's amount already includes every installment fee. Subtract the derived total fee to obtain principal; never add the fee again.
- `repayment_per_period` means the user's amount is one ordinary cash payment including its fee. Multiply it by the tenor to obtain total repayment, then subtract total fees for principal.
- `principal_total` means the user's amount is total principal before fees. Add `fee_total` or `installments_total * fee_per_period` to obtain total repayment.
- `principal_per_period` means the user's amount is principal in one ordinary period. Multiply it by the tenor, then add either the total fee or the per-period fee across the tenor.
- `fee_basis` chooses exactly one fee source of truth. `total` means `fee_amount` is the full contractual fee and the final period may absorb its minor-unit remainder; `per_period` means total fee is exactly `fee_amount * installments_total`; `none` means there is no fee.
- `regular_payment_amount` is optional. Send it only when the user explicitly supplied an ordinary cash payment amount; Vestry uses it as a consistency check, not as another source of truth.
- Vestry derives canonical principal, total fee, total repayment, and the ordinary cash payment. The final period absorbs only the minor-unit rounding remainder.
- If the user gives a purchase/signing date instead of the first due date, collect `first_due_date` separately rather than reusing it as `start_date`.
- When a source transaction or statement conversion already represents the purchase, Vestry enforces `exclude_from_budget=true` and `exclude_from_ei=true` for later principal payments to prevent double counting. An unlinked manual plan keeps scheduled payments in budget and expense/income reporting. Finance fees remain separately recognized expenses.
- `auto_post=true` makes every due period eligible for Vestry's recurring background posting lifecycle. There is no user-triggered auto-post step.

## Ask-user gate

Use **`ask_user_question` for every missing installment intake field**: account, category, budget tag, currency, frequency, preset tenor, computed repayment choices, first-due date choices, and **`name`**.

- For `name`, offer 2-4 sensible title suggestions derived from the user's context (for example the product, merchant, or purpose); the UI provides custom input, so do not add an "Other" option yourself.
- If you need multiple rounds of **`ask_user_question`** for installment setup, carry forward every previously confirmed installment field. Do not ask the user to reconfirm account/category/frequency/tenor once they already selected them unless the new message explicitly changes them or contradicts them.

## Proposal gate

Call `propose_installment` exactly once, only after every required field above is explicitly confirmed. The proposal card is the approval surface; do not ask the user to confirm in chat, do not restate the plan row by row, and never describe the plan as recorded before the tool result returns.
