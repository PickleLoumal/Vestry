# Vestry domain context

## Financial analysis scope

A Financial analysis scope is the immutable set of assumptions shared by every
ledger query in one analysis: calendar window, actor time zone, reporting
currency, category view, and exclusion policy. Aggregations within one query
must use these same assumptions. A Quantity formula may combine observations
from different queries in the same ledger while retaining each exact source
scope, including accounts, filters and dates. The scope fingerprint proves
source identity; it does not establish financial comparability.

## Dated cash projection

A cash event has one occurrence key, an economic posting date and a settlement
date. A booked occurrence supersedes its schedule. A purchase affects included
expense, a principal payment affects cash and a fee has its own recognition.
Unknown settlement leaves the cash path unavailable independently of income
and expense. Balances and flows use separate additive identities.

The observation date selects its calendar month. A custom range supplies
both endpoints, inclusive. A projection starts with the signed close-of-day
balance of liquid asset accounts, including overdrafts, and the period's
included net through the same date. The first projected day follows that close. A one-time additional payment
reduces each subsequent balance by its amount. Its daily capacity is the lowest
balance from the payment day onward less the reserve. The binding date is the
earliest close attaining that minimum on or after the payment. An existing breach or
unknown path leaves capacity undefined. Exact equality permits zero additional
spending. At capacity the lowest close equals the reserve. A positive excess
reduces that minimum by the increment. The first close below the reserve
can precede the limiting close and is found on the dated path.

With a daily plan, each date belongs to one budget. Dated rates
replace the base. An included commitment consumes the
budget of its posting date without moving its cash date. Category and tag caps
remain independent of this user-specified spending scenario.

The summary, daily path and event list share a source version. Revising the
projection retains that captured basis and records its parent. A deliberate
branch can use an earlier version. Replacing a current projection over the
same horizon in a later turn requires an explicit fresh read.
The evaluator, captured inputs and parent determine version identity. Different
views of that version share a single history entry, while restoring an earlier
rate on a later branch preserves the intervening changes. The active transcript
owns the available result roots. An implicit revision needs exactly one current
version for the active ledger or a standalone scenario.

A calculation with unbound input quantities remains available for analysis.
Only fully observed metrics qualify for independent numeric publication.
A delivery selects native summary cells, dated occurrences or parallel
scenarios from one program. The planner binds each authored query once.
Every event view inherits its summary's validated parameters and capture.
Projection field labels travel with their source through selections and reuse.
The answer compiler consumes a successful publication receipt and resolves the
selected fields against current evidence. It never reconstructs the plan.

## Category view

A Category view declares the aggregation grain of category analysis:

- `root` rolls every leaf into its top-level category.
- `leaf` groups by the selected ledger category ID.
- `full_path` groups by the complete hierarchy path.

Category filtering and Category view are separate concepts. Filtering selects
transactions; Category view controls how selected transactions are grouped.

## Financial metric availability

A derived financial metric is either `available`, with its numeric value and
calculation inputs, or `unavailable`, with a reason. Missing calculation context
must never be encoded as a numeric zero or a large sentinel value.

## Overview period series

An Overview period series is the canonical read model for one inclusive
Overview date range. It carries actual ledger position points for stock metrics,
exact date-clipped buckets for flow metrics, and the immediately preceding
equal-length comparison range. Net worth and liquid cash are never reconstructed
from income minus expense. Every Overview KPI, trend, and period total must
consume this same read model so results from different date contracts cannot be
combined.

## Goal metric history

Goal metric history is the canonical monthly read model for a Goal Analytics
date range. It evaluates the Goal's currently enabled factor definitions over
the complete requested ledger period, including dates before the Goal or its
current revision was created. It is distinct from revision-relative Goal health
history: health series answers how the Goal was assessed under definitions that
were effective at each point, while metric history answers how the currently
selected financial measures changed. Clients must not interpolate missing
points or substitute health snapshots for this series. Each point preserves the
canonical factor-observation scope, source revision, derivation, availability,
and evaluator identity. The healthy boundary is the chart baseline.

Goal cash-flow windows use the shared `CashFlowWindow` calendar contract.
Observations contain actual posted amounts through the observation date;
monthly averages divide these amounts by the selected calendar-bucket count.
An unfinished current month remains explicitly partial and is not extrapolated
to a full-month forecast. Pre-v4 run-rate snapshots keep their original value
kind and evaluator identity when replayed; new observations use v4 actuals.

## Global search

Global search is one authenticated, actor-scoped read boundary across Ledger and
RAG-owned entities. PostgreSQL full-text search and `pg_trgm` own matching and
ranking; the client does not issue one request per domain or re-rank results.
The command palette consumes the grouped `/search/global` contract and uses
server results with client-side filtering disabled.

## Unlimited database mode

Manual review and automatic approval submit ledger changes through `vql_propose`.
Unlimited admits `vql_write` with one nonempty `commands` array per ledger transaction. A single operation uses a one-element array.
All three modes use `vql_query` for ledger reads, and share one domain command
catalog, financial analysis methods and skill discovery protocol. A successful
write publishes a committed receipt containing the changed records.
The command catalog remains discoverable in every mode and describes the actual
transport and parameters: proposal commands in manual/automatic modes, direct
commands in Unlimited. Each admitted turn retains its mode and delegation grant
through tool permission and checkpoint resumes. A mode change applies to the
next message; disabling automatic approval revokes unspent delegation immediately.
Pending proposals remain manually actionable, and committed changes remain committed.
Budget and payment proposals bind an owned VQL result_id to the original private
read snapshot. The service owns revision checks; the model supplies business intent.
Budget writes return the same typed definition and allocation tables as budget
reads; execution forecasts and progress charts are not flattened into mutation receipts.
Unlimited retains the shared fact-citation protocol, typed read evidence and
deterministic answer verification; removing proposal workflows does not remove evidence.

## Attributed tool run

An Attributed tool run owns tool calls, evidence aliases, formula derivations,
and result projections for one actor-scoped analysis. Chat and the local tool
playground are adapters over the same run semantics.

## Analysis command

Analysis commands execute code in an owned workspace. The `analysis_exec` tool
declaration owns the model-facing filesystem and process instructions. Files
persist across calls; shell working-directory changes do not. The default
working directory is the writable workspace, and `TMPDIR` is private scratch.
The agent uses `vql_query` for typed ledger reads, projections, joins, windows,
aggregates and financial scenarios. Programs reuse immutable result IDs. File
exports and spreadsheet scripts can consume the same published data through
the read-only workspace SDK.

Execution semantics follow pinned Codex source, audited in
`artifacts/analysis-command-ablation-20260928/REPORT.md`. Non-interactive commands
receive EOF on stdin; interactive input requires `tty=true` with a controlling
PTY. Public process handles are independent of OS PIDs. Polls drain pending
output under one shared stream budget; completion retains a separate bounded
transcript. Cancellation wins until the single completion commit, including
during output validation. Persisted completion is not rewritten by late stops.
The model sees a process handle only while running. Successful VQL operations
publish their result IDs, field names and answer tokens independently of later
Python failures. Failure does not roll back committed writes or workspace files.
Polls return newly available results and diagnostics once; terminal archives
retain the complete execution. Full provenance stays in host snapshots and
bindings rather than being repeated in the model view.

File artifacts are registered through `VESTRY_RESULTS_PATH` or the tool's
`artifacts` parameter. A zero command exit status does not bypass artifact
validation. Published files are copied atomically into the owner/session's
durable artifact directory; their receipt and download identity survive
execution-workspace TTL cleanup and are removed with the session. The session
artifact catalog owns the UI file list; proposal spreadsheets remain projections
of canonical proposal groups.
If process monitoring fails and cleanup also raises, the monitor still commits
one failed result before signaling completion, retaining both diagnostic causes.

## Generation-time proof

A Generation-time proof is the private, immutable `ToolResultSnapshot` bound to
the exact Attributed tool run and tool call that produced canonical evidence.
An answer may cite evidence from an earlier run in the same actor-owned session;
verification therefore resolves proofs from each evidence item's stable origin
identity, never from the answer's current interaction ID. Proof resolution is
limited to the exact origin-run/call closure referenced by the answer graph.

Live evidence notifications are claim checks over the existing immutable
attribution records. Commit the record suffix and its frontier event atomically
under the run lifecycle lock; checkpoints acquire that same lock before their
row lock. Never serialize the full evidence catalog into the notification.
Live and replayed messages resolve only displayed references through an
owner-authorized turn membership and the advertised frontier. Presentation reads
omit proof manifests and calculation inputs; verification still reads the full
dependency closure. Historical inline events are read at the history boundary;
new events have only frontier metadata and proof readiness.

## Cross-turn evidence

Cross-turn evidence is canonical evidence reused by a later answer without
changing its evidence ID, source revision, source spans, confidence, formula
dependencies, or Generation-time proof identity. A later Attributed tool run
may expose a synthesis alias for that same evidence, but the alias is only a
model-facing handle and does not create a new evidence record or proof.

Tool projections share one evidence cell contract: a narrative/quote item has
`ref`, `value`, and `citation_marker`; a typed literal field or quantity has
`ref`, `value_marker`, and its canonical typed identity. The complete `value_marker` link carries
the producer-owned display and reference in one occurrence. The model projection
does not repeat it as `display_value` or a raw numeric value. Reference-only
markers retain `value` when line breaks prevent an inline label, including on
historical paths. Formulas resolve references to exact host-owned Decimals.
Quantitative cells and calculation operands do not repeat raw numeric values.
Published analysis outputs use these same references; command-local recipe keys
do not become public aliases.
An `EvidenceValueInline` already provides its source interaction and does not
implicitly add a second sentence-terminal citation. Explicit citations and
bound literal text use the same terminal-citation owner in prose, lists,
headings, and tables. Ordinary URL links retain navigation semantics.
This applies to full, analysis, evidence-only, and producer-specific views.
There is no per-tool duplicate catalog message. The initial/compacted catalog
projects only the selected working set; `ResponsesLoopState` v13 persists its
`visible_evidence_ids` for permission resume and compaction. The startup
migration preserves live v11 leases, approvals, tool outputs and checkpoint
hashes while removing the old catalog-delivery bookkeeping fields and the
`proposal_text_only_closeout` / `force_final_synthesis` tool-disable flags.
Clarification and incomplete/empty provider replies preserve available tools;
repeated no-progress frontiers fail explicitly after checkpointing.

Canonical answer documents restore their bindings for follow-ups. Retained tool
outputs and formula arguments are rebound using their origin frontier; a
compaction capsule keeps its selected evidence even if its prose omits markers.
A provisional summary from an interrupted run without a committed frontier
cannot replace valid source history.

Failed and interrupted turns retain committed inputs and complete tool pairs
from the validated durable frontier, without publishing unfinished answer drafts.
Stop cancels input still pending at the terminal transaction. Ordinary failure
records pending input in history for retry; this records the request, not successful
model or tool execution. Input resolution and canonical terminal history share the
turn lock and transaction.
Retiring an execution lease preserves this frontier until canonical history can
consume it. An active thread fork copies the same committed boundary into its
child while the source continues. Provider context assembly imports the frontier
and rebinds its references before replay; a raw message view is not sufficient.

Successful income/expense aggregate queries and populated calendar cash-flow
series remain available when recorded activity is zero. Transaction counts and
query bounds describe what was observed; zero records do not trigger onboarding
or prove that the ledger covers every real-world transaction. Unavailable sources
and missing accounts still do not produce numeric facts. Empty historical flow
results retain their explicit observed totals when reprojected.

Currency evidence is formatted by the backend as grouped amount + ISO code
(`31,701.46 HKD/月` for monthly amounts), using exact Decimal and currency
minor-unit precision. `EvidenceItem.presentation` is a validated, derived UI
projection: body, evidence details, streaming and copy use its strings without
frontend monetary arithmetic. Original `display_value`, source spans and proof
hashes remain immutable; history reads derive the current presentation without
rewriting stored evidence. Derived presentation is excluded from graph hashes.

## Quantity formula

A Quantity formula combines exact evidence values while preserving each input's
dimension, unit, and currency identity. Its producer must reject incompatible
arithmetic before publishing calculation evidence. A rejected formula is local
to that derived claim; it does not invalidate other evidence or results in the
same Attributed tool run. A quantity `measure` names its additive family, while
the semantic key's `metric_id` names its analytical role. A quantity
`semantic_role` distinguishes a live observation from a goal threshold, a
policy threshold, or a typed formula constant. Source dates on thresholds and
constants describe their provenance, not an observation period for the result.
Income, expense, and net-flow observations may therefore have distinct metric
IDs while sharing one cash-flow amount measure when a producer explicitly
derives their difference.

Source arithmetic retains exact Decimal values; formatting is applied only at
presentation. Explicit value references are checked against the source at the
authored decimal precision, not against an enumeration of display presets.
Publication retains the source's canonical display and identity. This check never
selects a reference for an unbound number or accepts conflicting units or signs.

The shared formula inference uses exact calendar bounds to average complete
period totals and exact rational scaling for year/month and week/day rates.
Month/day conversion has no fixed factor. An output cadence or a compatible
additive operand supplies the target cadence; the arithmetic must contain its
actual conversion factor. Unspecified units in raw user text may be constrained
by authored arithmetic and the output identity, including the output unit.
Structured producer identities are complete and are not reinterpreted as text.

Formula scope composition is deterministic and owned by the attribution Module.
Callers provide evidence references and typed constants, with no model-authored
scope mode or repeated source values. The Module validates source fingerprints
and ledger affinity, preserves complete query payloads, and composes their
provenance. All scoped inputs, including Goal thresholds, retain their complete
source identity and ledger affinity. The composition does not invent a shared
window. Tool execution and derivation binding use this same Interface; binding
rejects any output that replaces or drops its input scopes. Source scope
metadata is immutable when a result participates in another formula.

Compositions retain a flat, deduplicated set of original source scopes;
FormulaRecord owns the intermediate calculation graph. Authenticated user,
profile, and parameter provenance survives ledger-independent calculations.
Explicit simulation parameters use the same immutable source snapshot and
exact-value checks as other formula inputs. Their parameter authority and
simulation identity remain visible; verification proves the conditional
arithmetic, not that an assumed amount will occur. The retired calculator's
separate constant-provenance protocol is not part of this chain.
Unknown sources cannot gain trust through a formula. Different date windows
remain visible as different inputs; a successful formula does not imply that
their economic definitions are interchangeable.

## Comparable financial observations

A financial growth claim compares at least two dated observations with the same
measure, currency, entity scope, and aggregation contract. Period cash flow,
current liquid assets, and an undated profile balance are different measures and
cannot substitute for historical net-worth observations. When the required
second observation is absent, the growth claim is unavailable rather than
inferred from adjacent metrics.

## Model evidence reference

A Model evidence reference is the short, run-local `vN` identity projected to a
model for selecting canonical evidence. It may appear in a persisted provider
rollout, but it is never a durable evidence identity or shown to the user.
Protocol and UI reads retain attribution storage references. The canonical model
transcript loads the dependency closure of its visible references through an
actor-scoped record index, then hydrates only the selected primary-key ranges or
ordinal sets. Recursive selection returns coalesced ordinal ranges rather than
one address per record. Traversal starts from already loaded seed dependencies
and does not expand source/handle leaf records.
The index is derived from the existing evidence dependency owner in
the same checkpoint transaction; it stores no second copy of proof payloads.
Complete evidence coverage reuses the full frontier ranges without a batch-size
threshold. The transcript retains validated immutable records through context
projection. Checkpoint recovery uses the same storage decoder for its full
frontier; neither reader serializes typed records merely to decode them again.
Historical frontiers are imported as one run transaction; nested imports reuse
one rollback snapshot instead of copying the accumulated graph for every run.
Both reads retain record-count and graph-closure validation. Index migration
preserves stored ordinals and leaves proof validation at the read boundary.

History must rebind every such reference through its origin frontier and the
immutable evidence ID before exposing it in a later run. Every producer-backed quantitative value in an authored answer
uses a Model evidence reference; the server resolves it to the immutable
evidence handle and renders the canonical display value during streaming and
final publication. Opaque evidence aliases remain a compatibility input for
older in-flight runs, not a model-facing interface.

Evidence-bearing prose, lists, and tables are authored on attributable Markdown
surfaces. Fenced and inline code are for executable or literal code only and
cannot own evidence values. The authoring resolver removes an accidental fence
around evidence-bearing table content before preview and compilation so a
formatting mistake cannot create an attribution dead zone.

VQL cells expose the same source-preserving answer links for quantities, dates,
and literal text. Python selection uses `cell.value`; printing selected cells
retains their references for an authored synthesis. A result's `answer_token`
embeds all its rows and default columns. A focused native table is a VQL view
over the source or `Program.reuse`; Python list filtering leaves the original
immutable result's scope unchanged.

A Model evidence reference is a claim-local replacement slot, not a terminal
footnote. In prose and list items it must share an atomic claim with authored
semantic text; a detached value-only marker is withheld rather than becoming a
new claim. A typed table cell may contain only the reference because its row and
column provide the structural claim anchor. Repeating the same evidence in two
separately anchored claims remains valid and creates two distinct mentions.

## Deterministic quantity binding

Synthesis drafts and evidence-binding replies are private runtime state. Live
and replay publish the final answer only through the verified AnswerDocument;
commentary and work activity may stream while that finalization is pending.

Deterministic quantity binding is the finalization step that resolves a Model
evidence reference to one canonical evidence value marker. Reference resolution
is the only live identity path, whether or not the draft contains markers.
An explicit value link may omit its unit or frequency: its reference already
selects that identity, and publication renders the complete canonical value.
An authored conflicting unit, frequency, sign or number remains unbound; this
does not permit binding ordinary unreferenced numbers by equality.
Provider-written quantities remain visible and unbound with claim-local flags;
the runtime never guesses a binding from an equal number. Narrative source
citations select evidence but remain semantically unverified on the hot path.
Compilation,
verification, and evidence-graph defects never retract a non-blank answer:
affected claims are delivered as unverifiable or unsupported with zero
confidence, and a system-wide verifier outage is surfaced as an explicit
verification flag. Only the absence of answer text or a failure before an
answer draft exists prevents answer publication.

## Payment obligation

A Payment obligation is the canonical read-only projection of one amount that
is due or overdue. Its source remains a subscription, installment, or finalized
credit-card statement; the projection does not become a new source of truth.
Every obligation carries a stable source identity, occurrence identity, due
date, account identity, exact currency quantity, and a source-specific detail
snapshot. A future obligation has no transaction ID until it is posted.
For model reads, scheduled card charges and cash repayments are separate groups.
An occurrence appears once, with its own amount and date; the full installment
contract belongs to the plan-inventory read. The account-inventory model view
owns balances; finalized bills, payments and open-cycle forecasts belong to the
statement read. A derived statement retains its confirmation state in that view.

### Credit-card carry boundaries

`build_statement_drafts` owns the carry policy for all statement consumers.
Disabling carry on an issued statement starts subsequent **derived** statements
without that signed opening balance. It is a billing-segment control, not a
payment, write-off, bank reconciliation, or ledger mutation. The source bill and
posted account balance remain intact. A later bank-confirmed statement takes
precedence and reanchors subsequent derived balances.

At each observation date, the derived balance is the canonical posted debt plus
the issuer reconciliation difference, minus the signed excluded carry still
outstanding **at that date**. The same projection supplies the opening balance,
closing amount, daily curve, settlement, and payment options. Later payments do
not rewrite historical closing amounts or curves. Explicit payments to a newer
bill bypass excluded debt; unbound credits use FIFO within the derived plan.
Repayment assigned to excluded debt cannot also pay the new segment. This is
Vestry's planning allocation, not a claim about an issuer's interest-rate or
statutory payment allocation.

Purchase conversion credits reduce the card balance on their posting date, but
settle only statement snapshots containing the linked source purchase. They do
not pay an earlier unrelated bill. An unlinked conversion changes account debt
without establishing a statement settlement. The same eligibility rule governs
excluded-carry allocation. `settled_amount` is allocated post-closing debt reduction;
`cash_paid_amount` is post-closing cash repayment; `remaining_due` is the remaining
statement obligation. Payment charts and rings share the dated cash-payment series.

`excluded_carry_amount` is already removed from the derived closing snapshot;
never subtract it again from `remaining_due`.
`excluded_carry_settlement_amount` preserves the in-cycle add-back for raw
payments/credits applied to excluded debt, so the breakdown reconciles without
hiding posted transactions. Restoring carry recomputes from original postings
and controls. Credit balances retain their sign; confirmed bank amounts remain
authoritative. Manual-close/visibility rules remain separate from carry policy.

## Obligation query scope

An Obligation query scope is the immutable identity of one upcoming-payments
read: ledger/entity identity, actor time zone, as-of date, horizon start/end,
overdue policy, and source filters. Its scope fingerprint travels with every
obligation and summary so results from different ledgers or windows cannot be
combined or verified against each other. Ordering is deterministic by due date
and stable obligation identity. Projection failures are explicit `partial` or
`unavailable` states and never silently become complete numeric totals.

## Duplicate review group

A Duplicate review group is a unique connected set of ledger transactions that
may represent the same economic event. Pair matches are internal evidence;
review groups are the public analysis result.

## Ledger transaction aggregate

A Ledger transaction aggregate is the stable identity of one economic event.
It owns the transaction ID, ledger scope, tags, exclusion policy, request
idempotency, source identities, and immutable Journal revisions. It does not
duplicate account, amount, currency, date, description, category, or current
Journal state. Every mutation crosses the Ledger transaction Module and creates,
supersedes, or voids a Journal revision; no repository, tool, import, admin, or
automation path writes transaction or Posting rows directly.

## Account balance mutation lock

An Account balance mutation lock is the deterministic account-row lock acquired
by every Ledger transaction create, revise, void, and reconciliation before it
reads or changes the posting frontier. Multi-account writes acquire UUID-sorted
locks through one shared Module. A balance snapshot checked while this lock is
held remains valid until the enclosing database transaction commits.

## Credit-card payment action

A Credit-card payment action is one durable approval command containing the
statement identity and snapshot, funding account identity and live balance,
exact card/funding currency quantities, accounting date, over/under decision,
query scope, action contract version, and idempotency identity. Its transfer,
optional reconciliation Journal, statement attribution, and action receipt
commit atomically. A retry replays only an identical canonical action; a changed
decision, date, scope, amount, currency, or snapshot is an idempotency conflict.

## Current transaction projection

A Current transaction projection is the canonical read-only relational view of
one Ledger transaction aggregate's single posted Journal revision and its
Postings. It preserves the stable transaction ID while deriving account,
counter-account, amount, currency, type, date, description, category, source,
and current Journal identity from canonical rows. It is not persisted as a
second financial fact and cannot be written. Transaction lists, analytics,
imports, reconciliation, tools, evidence snapshots, and admin diagnostics all
read this same projection.

## Dream profile evaluation

A Dream profile evaluation is the durable result of one profile consolidation
attempt. It records an issued immutable generation-time Profile and current-fact
snapshot, evaluated claims, conflicts, stale claims, evidence references,
automation provenance, and the decision to either create a candidate update or
make no change. The issued snapshot remains the evaluation's evidence even if
unrelated live context changes; only Profile revision drift blocks its write.
Callers identify the issued snapshot and submit minimal structured operations;
the server derives revision and integrity identities from that snapshot. Each
changed operation owns either scalar snapshot-evidence references or an explicit
profile-maintenance reason, so evidence is never bound through positional arrays.
A no-change evaluation is an auditable outcome but never creates a Dream profile
revision. Only a committed update evaluation may create a revision. In a Dream
Automation, a successful update or no-change commit also owns terminal publication
and memory staging; it does not require a second model-authored finalization tool.

## Tool execution snapshot

A Tool execution snapshot is the immutable, request-scoped execution view
compiled from the canonical `ToolRegistry`. It binds the complete versioned
catalog, the exact provider-visible declarations, admission request, custom
handlers, permission and resource policy, and result/evidence contract under
one content-derived snapshot ID. Searchable capabilities remain executable in
the snapshot even though only `tool_search` and `use_tool` expose them to the
provider. Chat query text may guide model intent but never synthesizes or
narrows the admission request; only a typed `ToolPoolRequest` owned by the
runtime route may constrain capabilities. The provider call, tool-call resolution,
scheduling, and permission pause use the same snapshot;
runtime attribution wrappers may replace handlers only as a complete one-for-one
binding without changing the contract identity. Permission resume verifies the
contract digests of the pending and deferred calls under the persisted admission
request. Unrelated catalog changes do not invalidate consent. Historical pending
records without per-call digests still require their original snapshot identity.
Chat and Automation turns persist the same versioned resume-compatibility digest over their
immutable admission request, every admitted tool (including searchable targets),
provider declarations and invocation pipeline. Unrelated catalog changes may
advance the full snapshot identity only when this saved digest still matches;
provider, model, original request and execution permissions remain pinned.
Legacy checkpoints without this proof require the original full snapshot ID.
Terminal publication reads committed canonical history and retains the stored
attribution reference; it does not restore provider-native history or executable
proof graphs. Recovery still validates the complete checkpoint. Approval cleanup
projects only pending call identities, arguments and admission policy, and runs
after durable terminal delivery while the actor keeps the next turn queued.
Direct Python callable behavior is fingerprinted
in the snapshot; changes in transitive services require an explicit tool
`contract_version` advance. Durable frontiers persist the normalized tool-pool
request so an evolving route such as onboarding resumes from the latest
compiled snapshot rather than reconstructing an earlier admission view.

## Tool invocation outcome

A Tool invocation outcome is the immutable result of one invocation policy
pipeline. It records separately whether the handler started or completed,
whether side effects are impossible, possible, or uncertain, whether result
publication was allowed or suppressed, and whether the next action is model
repair, runtime retry, reconciliation, or ordinary continuation. Output and
evidence validation happen after the physical handler boundary and therefore
must never be reported as non-execution or rollback. The handler's typed
producer result is validated before a domain failure is
classified; successful results may then cross a separate ToolDef-owned
evidence-materialized validation phase. Neither phase may synthesize fields
owned by the other. The canonical result, model projection, UI projection,
public audit record, telemetry preview, and
durable replay envelope are projections of this one outcome. Exception class
names and messages are internal telemetry only and never enter model- or
user-visible summaries. Durable tool results carry the versioned outcome
envelope, and the Tool execution snapshot includes the invocation-pipeline
revision so an older envelope cannot resume under new semantics.
