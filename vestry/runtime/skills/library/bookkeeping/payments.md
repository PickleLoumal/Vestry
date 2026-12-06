# Payments and foreign currency

For a credit-card statement payment, read `account.payment_options` for the selected card, statement and funding account. Use the statement ID, payment date and the user's choice of full, minimum or custom payment. A custom amount is in the statement currency. For cross-currency payments obtain `funding_amount`, the actual debit in the funding account's currency. Both amounts matter even when their numbers happen to match. Use `cash_paid_amount` to assess minimum-payment coverage.

Submit `payment.pay_statement`. In approval modes bind `source_result_id` to the options table's `result_id`. In Unlimited mode pass the statement and funding identities and amounts directly.

For example, a custom USD 80 statement payment funded by HKD 626 uses these direct-write parameters. Substitute the selected identities and actual payment date.

```json
{"account_id":"usd-card","statement_id":"october","funding_account_id":"hkd-bank","payment_date":"2026-11-02","mode":"custom","custom_amount":80,"funding_amount":626}
```

For an ordinary cross-currency transfer, record the amount and currency sent plus the actual amount and currency received. If the received amount is missing, offer a transaction-date FX estimate and let the user enter the bank amount or defer. Pass the confirmed `settled_amount` and `settled_currency`. The ledger derives the executed rate and fee/FX loss. For purchases and income, keep the original amount and currency; include a supplied bank settlement and ask for it if the service reports a missing rate.
