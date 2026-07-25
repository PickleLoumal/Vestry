# Evidence

## Internal source anchors

Read the live files before relying on these summaries; line numbers may drift.

- `vestry/ledger/services/credit_card_statements.py`
  - Defines cycle generation, statement equations, carry-forward boundary, manual-close allocation, and effective FIFO `paid_amount`.
- `vestry/ledger/repositories/credit_card_statement.py`
  - Materializes open/closed rows, prunes superseded projections, derives `is_open` from dates, and serializes carry/manual-close fields.
- `vestry/application/services/credit_card_payment.py`
  - Executes payments and exposes cash-based payment response fields.
- `vestry/application/services/ledger_reads.py`
  - Builds card previews and upcoming obligations through `_pending_card_statement_by_account`.
- `frontend/src/pages/AccountDetailPage/index.tsx`
  - Computes display status and renders statement balance, carry controls, and manual-close controls.
- `tests/test_credit_card_statements.py`
  - Establishes carry-forward and manual-close allocation behavior.
- `tests/test_credit_card_statement_repo.py`
  - Establishes closed-but-unpaid/overdue status and timeline behavior.
- `tests/test_credit_card_payment_service.py`
  - Establishes remaining-due and payment-response behavior.

Particularly important existing contracts:

- A closed unpaid statement remains active in the timeline when past due.
- A fully settled past-due statement allows the active marker to advance.
- Disabling carry resets the next cycle's previous balance without rewriting the source statement.
- Manual close moves later activity to the next cycle without recording settlement.

## External domain evidence

Use these as terminology/invariant references, not as jurisdiction-specific legal advice.

- CFPB Regulation Z, periodic statements:
  https://www.consumerfinance.gov/rules-policy/regulations/1026/7/
  - The closing date and balance outstanding on that date are disclosed separately from the payment due date and late-payment costs.
- CFPB credit-card contract definitions:
  https://www.consumerfinance.gov/data-research/credit-card-data/know-you-owe-credit-cards/credit-card-contract-definitions/
  - A bill states the amount owed at the end of the billing period and the minimum payment due by the stated due date.
- CFPB grace-period explanation:
  https://www.consumerfinance.gov/ask-cfpb/what-is-a-grace-period-for-a-credit-card-en-47/
  - The grace period runs between the end of the billing cycle and the payment due date.
- Chase closing-date explanation:
  https://www.chase.com/personal/credit-cards/education/basics/what-is-a-closing-date-on-a-credit-card.html
  - The closing date ends the billing cycle; the due date normally follows later.
- Chase statement-balance/current-balance explanation:
  https://www.chase.com/personal/credit-cards/education/basics/statement-balance-vs-current-balance
  - Statement balance and later current balance are distinct; carried balances and post-close purchases must not be conflated.

## Evidence discipline

- Prefer Vestry's explicit product contract when it intentionally differs from issuer convention.
- Require that divergence to be named, persisted, tested, and visible to the user.
- Do not use external convention to overwrite a deliberate Vestry rule silently.
- Do not use user expectation alone to redefine accounting fields whose current behavior is established by code and tests.
