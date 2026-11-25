# Transaction import

## Normalize and retain the source

For email batches, group notifications and statements by economic occurrence.
A bill can corroborate a payment; count a separate payment only when supported.
Register the normalized payments in one transaction artifact for classification.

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

Save the range, artifact reference, confirmed decisions, open questions and mutable
normalized rows in `$VESTRY_WORKSPACE_DIR`; use `import-state.json` for progress.
Use `$VESTRY_OUTPUTS_DIR` for registered snapshots. Resume from the saved workspace
path and reuse the artifact and catalog results. Return concise counts and open
questions. Empty account/category catalogs establish a new ledger.

## Resolve accounts and meaning

Read existing accounts and resolve similar names against the user's intended real
account. Internal transfers require ownership of both accounts. Group unclear
purposes, pending/closed records and refund questions into concrete choices.
Preserve each requested source record. For separate refund cash-in, retain the
original spending tag and explain its reporting treatment. Obtain the user's
choice before netting or skipping records.

Create missing accounts through `vql_propose` with `domain="account"`,
`action="change"`. Ask for a dated opening balance or let the user defer it;
deferral omits both opening-balance fields. Reuse the category tree and propose
needed categories together through `domain="category"`, `action="change"`.
Keep user-confirmed category/tag assignments in the artifact and leave the
remaining classification to the batch workflow below.

Continue from the returned proposal state. For a pending setup card, explain that
the user should approve and reply “好了” to resume the requested import. After
execution, refresh the affected catalog once and continue within the same scope.

## Classify the requested batch

Query VQL `transaction.classification` with the artifact. Pass `limit` for a
requested batch size; it selects rows after excluding imported occurrences and
repeated source IDs. The service owns source matching, category/tag judgments,
batched choices and its calculation budget.

Returned `matches` distinguish proven duplicates from possible financial matches.
Keep possible matches in the draft for review. Pass confirmed exclusions as
cumulative `exclude_rows` against the original artifact. Historical rows lacking
source IDs require review of their financial matches.

Apply returned category/tag suggestions to normalized rows in the analysis
workspace. Suggestions are editable draft judgments; raw judgments remain
accessible by reference. Keep unresolved optional fields unset and identify them
for review. Ask only for missing required transaction facts. Preserve each row's
purpose: a confirmed subscription charge retains Fixed Expenses while an ordinary
entertainment purchase can use Daily Expenses.

Submit user classification answers as cumulative `resolutions` with row numbers
and confirmed category IDs/tags, using the original artifact and returned
`classification_ref`. The service reuses unchanged judgments. At a cost-limit
stop, preserve the draft and explain the limit.

## Submit and complete

Submit normalized `rows` through VQL `transaction.insert` using the selected
mode's command transport. Preserve original occurrence IDs across batches and
retries. Check current proposal state before continuing a batch and keep further
batches scoped to the user's request.

Report completion from live proposal state and approved item count. Use cadence,
amount and purpose to identify possible recurring charges, retain candidates in
import state, and offer future schedule creation after the import completes.
Use the subscription skill for confirmed future schedules. The imported records
already represent historical charges. Schedule setup is an optional next action.
Investigate balances on request or for a concrete discrepancy, checking actual
snapshots and postings before attributing a cause.

## Historical balance treatment

Ordinary movement changes balances. If the user explicitly confirms that existing
dated observed balances should be preserved, set `balance_effect="backfill"` on
those rows. The backend requires dated evidence for each affected account and
adjusts the technical opening basis atomically. Diagnose missing or conflicting
observations from their sources. Record a genuine bank correction as a separate
dated economic fact.
