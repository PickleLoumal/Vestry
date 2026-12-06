# Transaction import

## Normalize and retain the source

For one emailed purchase, use the requested dates and sender, matching the merchant and card suffix/currency when unique. A message ID can identify one purchase; assign distinct stable source IDs to purchases on a statement and reuse them on retry.

For email batches, group notifications and statements by economic occurrence.
A bill can corroborate a payment; count a separate payment only when supported.
Pass normalized payments as native `rows` to VQL. Preserve the payment date separately from the notice arrival date.

For attached files, load the attachment with `analysis_exec`, using the table-reader options in its
metadata or `$VESTRY_DATA_DIR/_manifest.json` for headers, delimiters, quoting and
lexical values. If profiling failed, inspect the raw structure before selecting
columns. Normalize the full requested date range, combine linked transfer sides,
and register a JSON transaction artifact. Requested counts apply to normalized
transactions.

Retain product/service/purpose, counterparty and occasion evidence in each row's
`notes`, alongside its short display description. Preserve occurrence identities
in `sources: [{provider, external_id, account_id, data}]`. An explicit balance
correction uses `sources[].record_kind="balance_adjustment"` and retains its
income/expense direction and adjustment semantics.

For file imports that span batches, retain the artifact reference, confirmed
decisions and open questions in the workspace. For native rows, retain their
input order and reuse the returned classification reference.

## Resolve accounts and meaning

Read existing accounts and resolve similar names against the user's intended real
account. Internal transfers require ownership of both accounts. Group unclear
purposes, pending/closed records and refund questions into concrete choices.
Preserve each requested source record. For separate refund cash-in, retain the
original spending tag and explain its reporting treatment. Obtain the user's
choice before netting or skipping records.

When accounts or categories are missing, select the creation contract for the
current approval mode from `vql_describe`. Ask for a dated opening balance or let
the user defer it. Group needed categories together. Continue after the command
commits or its proposal is approved, using the returned identities.

## Classify the requested batch

Query VQL `transaction.classification` with `rows` or the registered `items_artifact`. Pass `limit` for a
requested batch size; it selects rows after excluding imported occurrences and
repeated source IDs. The service owns source matching, category/tag judgments,
batched choices and its calculation budget.

For matching alone, query `transaction.classification_matches` with the normalized
rows. To match and classify, request both views in one program with the same
parameters. Each match identifies its input row and posted transaction IDs.
`imported` and `repeated_source` identify known occurrences. `possible_duplicate`
lists financial candidates for review. `unmatched` covers the supplied accounts,
payment date, direction, currency and amount. Resolve `source_conflict` or
`insufficient_fields` before relying on a negative result.
Keep possible matches in the draft for review. Pass confirmed exclusions as
cumulative `exclude_rows` against the original input. Historical rows lacking
source IDs require review of their financial matches.

Apply returned category/tag suggestions to the normalized rows. Suggestions are editable draft judgments; raw judgments remain
accessible by reference. Resolve a category for every income or expense and one
budget tag for every expense before submitting it. Ask for unresolved required
choices together. Preserve each row's
purpose: a confirmed subscription charge retains Fixed Expenses while an ordinary
entertainment purchase can use Daily Expenses.

Submit user classification answers as cumulative `resolutions` with row numbers
and confirmed category IDs/tags, using the original input and returned
`classification_ref`. The service reuses unchanged judgments. At a cost-limit
stop, preserve the draft and explain the limit.

## Submit and complete

Submit normalized `rows` through VQL `transaction.insert` using the selected
mode's command transport. Preserve original occurrence IDs across batches and
retries. Check current proposal state before continuing a batch and keep further
batches scoped to the user's request.

For recurring-charge analysis, retain candidates identified by cadence, amount and purpose. If the user requests a future schedule, use the subscription skill.
Investigate balances on request or for a concrete discrepancy, checking actual
snapshots and postings before attributing a cause.

## Historical balance treatment

Ordinary movement changes balances. If the user explicitly confirms that existing
dated observed balances should be preserved, set `balance_effect="backfill"` on
those rows. The backend requires dated evidence for each affected account and
adjusts the technical opening basis atomically. Diagnose missing or conflicting
observations from their sources. Record a genuine bank correction as a separate
dated economic fact.
