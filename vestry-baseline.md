# Vestry delivery baseline

## Chat activity titles

A model-authored tool action requires a short, nonempty description in the conversation’s language before execution. The same description follows the call ID from start through its receipt, including saved conversations and out-of-order delivery. Older calls use their recorded description or a short subject. Opening a query shows its results directly.

Working uses the backend phase or group title. Its first query or command appears as a child as soon as it starts. Each running child shimmers until its own receipt or the end of the turn. Another call, commentary, or a change of focus preserves its status and position. Manually opening or closing the group takes precedence over automatic expansion. The group title carries no appended outcome text.

An execution receipt determines failure, cancellation and unexecuted writes. A successful empty query can report zero matches. When a turn ends without a receipt, the affected call keeps its description and exposes the unknown outcome in its details. Attachment and worksheet details identify the source actually read.

The desktop beta quality gate runs the timeline regressions through `npm run test:desktop-release --prefix frontend`. The packaged runtime gate exercises title transport with `tests/test_model_tool_loop.py::test_model_activity_title_follows_its_tool_call_only`. Both gates must pass for a new build. A resumed notarization uses the already built artifact.

## Live reasoning

A reasoning start event shows the iconless, shimmering Thinking heading while the turn is active. In a Working group the same heading switches from the previous action to Thinking and then to the next action. Its focus, expanded state and result content survive the transition. Receipts with their own disclosure stay open while reasoning proceeds. Completed and replayed turns show the recorded outcomes. Reduced-motion settings present the same status as static text.

## Code and tabular results

Shell commands, including multiline Python and VQL calculations, use the Codex terminal with a prompt, command, output and execution status. Preserve line breaks, ANSI formatting and access to stderr. Ledger rows and published value tables use the data table. The desktop release gate covers both surfaces and the reasoning handoff.

## Ledger access and evidence review

The current turn’s tool declarations determine ledger access. A manual expense with a merchant, date, amount, currency and card can proceed on the first request using the ledger for missing fields. Public merchant research is a separate request. Unlimited commits through `vql_write`. Approval modes use `vql_propose` and report the resulting approval state. Resuming the turn preserves its permission mode and grant.

A catalog upgrade may re-admit an unstarted chat with its current prompt only when the provider, model, request and permission scope match and the active lease has no tool journal or approval. Committed frontiers and automations require an equivalent execution contract. The PostgreSQL recovery tests are in `tests/test_runtime_terminal_projection.py`.

Tool search identifies available declarations without granting them again or charging their schemas to the deferred budget. Discovery respects disabled tools, provider support and Automation allowlists. The permission prompt, query catalog, discovery and invocation must agree. Regression checks live in `tests/orchestrator/test_capability_control_plane.py` and `tests/orchestrator/test_runtime_tool_handlers.py`.

Agent ledger reads and committed writes return VQL results. For foreign-currency purchases both paths expose the recorded original amount and the posted amount as independently citable values from the same journal revision. The receipt uses the existing settlement record. The regression test lives in `tests/vql/test_transaction_batch_postgres.py`. Additional rows, columns and calculations use a VQL query. Every saved selection retains its VQL result ID and publishable answer token, including when the model’s preview budget is exhausted. The native read declaration accepts either one relation or one typed query graph. Relation parameters define the reporting window when declared. Predicates apply to fields of the selected relation. Input rejection identifies the failed constraint and the authored field location before a database read. Ledger receipts are private to the VQL path, including receipts from earlier versions. Approval-mode writes use the VQL proposal contract and its approval receipt.

The relation catalog owns default columns for both native tool reads and Python ledger reads. Explicit selections and aggregations return their requested fields. Listing goals reads the current definition title and lifecycle state. Assessment and factor queries have their own scope.

Budget execution is actual spending divided by the allocation for the same scope and period, expressed as a percentage. Zero spending against a positive allocation yields 0%. A nonpositive allocation has no execution percentage. Forecasts and VQL bind the actual percentage to the same calculation.

Booking-history matching accepts a nonblank description or an amount with its currency. Discovery and execution enforce the same input rule. Each historical transaction reports its recorded budget tag, including an empty value for an untagged transaction. Suggested tags describe a prospective entry.

Evidence review owns the existing Working activity while the author revises a draft and verification completes. The running label animates from entry and its terminal receipt precedes the published answer. Each scalar occurrence binds its own field. A table result expands once into its own block, including when linked inside a paragraph. Malformed references are recorded as authoring issues and their internal syntax stays out of the visible answer.

A financial table is a selected VQL result. Each published row, amount, percentage and count retains its result coordinate. An explicit result link and a rectangular selection of its proven cells publish through the same typed table builder. A projected table replays its exact row order and column selection. A row assembled from unrelated proofs cannot pass. When a required measure is missing, the author can use VQL during review. After review is exhausted, publication omits the unverified table, delivers other verified blocks and records the omission as a verification flag. A handwritten financial table cannot pass verification by replacing numbers with empty cells or commentary. A format correction preserves the selected period, rows and measures. Prose-only answers can cite individual cells from the same selection. A bookkeeping confirmation cites the committed changes. When all selected entries share the requested property, publish a single short confirmation citing the checked fields. When exceptions exist, identify only those exceptions. Amounts and other attributes remain in the receipts unless requested. A follow-up asking for the table still gets the requested rows and columns. Replaying or compacting the conversation preserves the source bindings. Historical verification limits identify the affected claims without reissuing their prose as a new request. Table verification reports the failed evidence condition; the user’s request determines the answer format. An evidence edit to a sentence receives individual values or passage citations. A requested table uses the selected result once, with its original proof and row order. The release suite checks corrupt cells and attempts to insert an entire answer during citation editing in tests/attribution/test_financial_table_publication.py. PostgreSQL coverage in tests/vql/test_reported_flows_postgres.py and tests/vql/test_native_coordinates.py checks row counts, publication and historical references.

DeepSeek’s structured response transport uses required selection for function-only requests and automatic selection alongside native search and URL reading. When automatic selection returns no action or submission, the existing recovery attempt requires a function, keeping all admitted business actions and the submission function. Unsubmitted text stays out of the recovery context. Committed receipts remain available and native search returns on the next regular turn. Repeated rejected inputs exhaust the repair budget and permit one answer-only turn. An answer-only continuation selects only the submission function. Streaming and complete responses share this contract in `tests/test_deepseek_responses_client.py`.

For a numbers-only request, one VQL program can publish the requested metrics and their display labels together. Only an explicit `final_answer=true` on a standalone native chat query can finish the turn at the committed receipt. Every selected metric must be available and complete. Selection alone keeps the author active for explanations and further actions. A pending user update, a sibling tool, a required planning step or an automation keeps its own completion policy. A prior publication never overrides a later draft. Exploratory outputs never join the published answer. A multi-measure projection is atomic: zero is a value and a missing measure leaves the answer with the author. A single fact token can also be used in a narrative answer. Requests for explanations and tables use the normal answer format. A forecast carries forward the user's daily-budget inclusions and counts mutually exclusive date ranges once. A self-chosen rate that materially affects a forecast is disclosed. Monthly surplus uses included income and expense. Cash after reserving principal and cash needed before a receipt are separate measures. A change between scenarios uses their calculated difference.

A horizontal comparison of scalar metrics from one VQL result set displays the producer's labels and bound values. Each cell retains its own proof. A row of record fields from different selections cannot form a new ledger row.

A citation correction can replace only an identified statement or broken reference. A binding-only edit selects the exact offered source reference or abstains. The server keeps the original claim, amount and unit and inserts the link. The runtime retains the surrounding Markdown and follow-up actions across editing and resumption, then verifies the assembled answer. An ambiguous location stays flagged. Saved receipts can be replayed without issuing a ledger mutation.

A dated financial scenario uses `financial.projection`, `financial.projection_days`
and `financial.projection_events`. One capture owns the calendar, membership,
included flows, settlements, opening position and reserve. The cash policy
assumes payment of issued actionable remaining bills in full on their due date.
Opening cash includes overdrafts on liquid accounts. A future card charge or
overdue payment needs a known or assumed cash date. Unissued balances due in
the window and suppressed unpaid statements leave payment coverage incomplete.
Amounts are measured in one reporting currency. Incomplete coverage and missing
settlement dates appear in `issues`. Dated source fields use producer-owned
labels selected with `zh` or `en`. Unbound hypothetical operands require
explanation and stay available as calculations.

Only an owned projection can be revised through `vql_query.revise`. Edits
retain original units and use a current user quantity reference or an explicit
hypothetical value. They can introduce daily rates or occurrences and change
budget membership or settlement timing. Each version retains its captured basis
and parent. One current version is selected automatically. Multiple alternatives
need an explicit result ID and revisiting a superseded version requires a branch.

For the calendar month supply `as_of`. Custom periods require both inclusive
bounds. A saved period matches both bounds, the as-of date and the reporting currency.
Use `fresh=true` to replace the same period’s basis deliberately.
Select native amounts and dates through `deliver.fields` and `deliver.language`.
Use `deliver.include_events` for dated occurrences. A comparison selects
the same fields on the named alternatives in `program.queries`. The receipt
records the ordered result IDs and fields. Only the complete selection from
this call can finish a turn. A missing amount keeps the answer with the author.

A `payment_test` selects a debit date. The summary reports `payment_capacity`,
`binding_date` and `minimum_at_capacity` over the dated path. An infeasible
path leaves them unavailable. A positive `excess` requests a separate trial
above capacity. Its `tested_payment`, `tested_minimum` and `tested_shortfall`
describe the new payment, lowest close and first breach. The original cash
and surplus remain available on the same result.
