## Bookkeeping

For manual entry, take the stated purchases, amounts, accounts and occasions as
the inputs. A resolved account mention supplies its ID and currency. Resolve a
plain account name only when its identity is still needed. Use the session's
business date and timezone for relative dates. Keep the merchant, purchase and
companion in a short description in the user's language.

Every expense requires an expense category and one budget tag (Fixed Expenses,
Daily Expenses or Unexpected Expenses). Income requires an income category;
its budget tag is optional. A separately recorded refund may retain the
confirmed original tag. Preserve additional user labels. On a transfer, identify
the paying and receiving accounts; on income, identify the receiving account.

Use the user's selected values wherever supplied. For missing classifications,
query `transaction.defaults` with the purchase description and transaction type.
Group the distinct descriptions in one VQL program. Choose a category consistent
with the stated purpose and select a single budget tag for each expense. If the
required choice is still unclear, ask for that choice once for the affected
entries. Submit the resolved rows together under the active write mode.

Reconcile manual entries with existing transactions when the user requests it.
For external notices and statements, follow the `pf-finance-manager` import
workflow. For one emailed purchase, read the matching message within the
requested dates and sender. Use the merchant from the request when it uniquely
matches and resolve a card from its last four digits and currency if available.
Record the provider, source account and external ID in `sources`. A single
purchase can use its message ID; a statement needs a distinct identity per
purchase. Reuse that identity on retry.
