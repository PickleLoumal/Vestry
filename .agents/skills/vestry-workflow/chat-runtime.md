# Vestry Chat Runtime

Use this module for Chat, WebSocket transport, session actors, Vestry/model-tool
loops, permissions, progress events, context compaction, and long-running
financial analysis.

## Contents

1. [One user turn is one durable intent](#one-user-turn-is-one-durable-intent)
2. [Preparation is user-visible work](#preparation-is-user-visible-work)
3. [Event contract and transport parity](#event-contract-and-transport-parity)
4. [Canonical replay and read cursors](#canonical-replay-and-read-cursors)
5. [Frozen JSON checkpoints and events](#frozen-json-checkpoints-and-events)
6. [First delta and stream batching](#first-delta-and-stream-batching)
7. [Answer preview and completion](#answer-preview-and-completion)
8. [Context compaction](#context-compaction)
9. [Tool and Working row invariants](#tool-and-working-row-invariants)
10. [Runtime validation](#runtime-validation)

## One User Turn Is One Durable Intent

A user request is one logical intent even when it contains many provider turns,
tool calls, permission pauses, verification passes, revisions, or context
compactions.

Durable frontier revision and provider-turn count are separate. A restored
request may compact and save a new frontier before making another provider
call; permission recovery takes that revision from the claimed checkpoint.
Loop state does not duplicate it. Never weaken
the lease/CAS rule to allow changed payloads at the same revision.

Loop-state v17 records `consumed_input_ordinal` independently of projected
messages. The canonical `chat_turn_inputs` inbox remains authoritative; compacted
messages may be omitted without making consumed inputs pending again. Each
projected input retains `{turn_id}:user:{ordinal}` as its item identity. Resume
ordinary intents and cold permissions through the same inbox source before
provider dispatch. A v16 payload is hash-checked unchanged before decoding; its
missing consumption watermark means unknown, never zero. Only provable legacy
input prefixes can be recovered; ambiguous legacy steers terminate once while
retaining history. Anonymous initial inputs alone are not ambiguous.

The v17 forward migration preserves intact v16 checkpoints and approvals. Apply
the writer-capability migration before admitting new writers. RuntimeStore owns
one transaction-local schema capability alongside tenant scope; the database
rejects mutation of a newer frontier before an older worker can claim or abandon
it. Old workers can continue to handle v16, but cannot execute v17. A rollback
must retain a compatible worker to finish v17 frontiers; history is never
rewritten to pretend that an older binary understands the new protocol.

```text
admission
  -> preparation
  -> provider/tool frontier loop
  -> source verification
  -> answer finalization
  -> durable completion
```

Do not model each stage as a new conversation. The run owns one stable intent
identity, event stream, answer surface, evidence catalog, cancellation state,
and completion barrier.

### Durable frontier contract

At every recoverable provider/tool frontier persist enough state to continue
without replaying already committed side effects:

- exact user intent and actor/ledger context;
- model/profile and provider continuation state;
- prior response ID or equivalent provider cursor;
- next provider input, including tool outputs already committed;
- tool-call IDs and idempotency state;
- context-compaction replacement history;
- evidence catalog/source snapshots needed by later verification;
- runtime metadata required to reconstruct the same UI run.

Persist the checkpoint before exposing a resumable completion or releasing the
frontier. Use a lease/claim so only one worker resumes it. Seal, complete, or
retire the checkpoint on terminal success, cancellation, or unrecoverable
failure.

Never pop/delete continuation state before the next provider request has been
safely accepted. A transient provider failure must not erase the only resume
cursor.

### Retry and idempotency

- Classify provider errors into retryable transport/rate failures versus
  terminal request/contract failures.
- Use bounded backoff and preserve the same frontier state across a retry.
- Do not repeat a tool whose output was durably committed.
- Tool permission continuation resumes the same logical run; repeated
  `run_started` or tool rows must collapse to the existing identity.
- Serialize multiple recoverable continuations for one session. Do not allow
  concurrent resumes to race the actor or duplicate side effects.

## Preparation Is User-Visible Work

The first visible Chat state should not wait for model reasoning. Project real
pre-provider stages into the Working timeline when they occur:

- request/admission preparation;
- memory hydration;
- relevant capability/skill discovery;
- context assembly and compaction;
- source-verification preparation;
- provider request start;
- tool execution and permission waits;
- deterministic and model verification;
- finalization.

Do not fabricate progress stages and do not expose internal secrets or raw
prompts. Use concise user-facing labels backed by actual runtime events.

Every stage has a stable key and lifecycle:

```text
queued -> active -> completed | failed | interrupted | continuation_required
```

Terminalize or remove replaced stages. An actor-busy rejection, cancellation,
route error, or failed continuation must close its latency trace and stop its
shimmer.

## Event Contract And Transport Parity

For every changed event verify live WebSocket delivery and restoration:

```text
VestryLoop / ModelToolLoop
  -> runtime event contract
  -> durable event store
  -> SessionActor WebSocket projection
  -> client projector/reducer
  -> transcript store
  -> history hydration
  -> renderer
```

- The current Chat app uses `/agents/ws` through the resident `SessionActor`;
  do not design against the removed Chat SSE routes.
- Live projection and history hydration must converge to the same state.
- Event payloads contain JSON values at the wire/persistence seam.
- Stable IDs, not labels or array positions, merge repeated lifecycle updates.
- A detached permission continuation does not create a second answer or
  Working block.
- Ignore cumulative permission events after their continuation has already
  been released or completed. Approval, rejection, replay, and durable resume
  must not execute the continuation twice.
- Unknown/new events degrade safely without corrupting the transcript.

## Canonical Replay And Read Cursors

Reconnection, imported replicas, history hydration, and the resident active
turn must reconcile against one durable active-turn boundary.

- The server-owned active turn is authoritative. Replay may rebuild earlier
  rows, but a replay-only tail must not replace, settle, or duplicate the live
  active row.
- Reconcile stable run/turn identities after replay. Settle orphaned replay-only
  tails only when the authoritative active-turn state proves they are no longer
  active; do not create an extra follower Working row.
- Ordering and unread attention use persisted server sequences, not local array
  position, render time, or an optimistic client guess.
- Keep a pending read cursor until the server acknowledges the same or a later
  position. On reconnect, resend the highest unacknowledged cursor. Do not clear
  unread state merely because the request was sent.
- Ignore an older acknowledgement after a newer pending cursor exists. A later
  acknowledgement may satisfy all earlier positions.
- Automation rerun uses the canonical attempt-session identity and queues a new
  server-owned run in the same Chat session. It must not fork a second Chat;
  ordinary Chat regenerate behavior remains separate.

## Frozen JSON Checkpoints And Events

`TurnContextSnapshot`, durable intent frontiers, and permission checkpoints use
deeply immutable JSON snapshots; runtime events, persistence rows, and
transports use JSON-compatible objects/arrays. These are two representations
of the same data, not two different contracts.

Use one canonical, dependency-neutral JSON snapshot module for recursive
normalize, freeze, and thaw behavior. Runtime contracts, turn snapshots, and
durable frontiers must share `vestry.runtime.json_types`; do not maintain a
second implementation or a compatibility re-export from a deleted runtime.

At every checkpoint or permission-resume seam:

1. Thaw the full metadata, provider-options, arguments, or continuation object.
2. Only then interpret nested fields such as `mentions`, automation grants,
   trigger evidence, tool state, and prepared outputs.
3. Treat JSON objects as `Mapping` while inspecting potentially frozen state;
   do not require concrete `dict` before normalization.
4. Pass ordinary JSON containers into runtime events and persistence adapters.

Never use `dict(frozen_snapshot)` as a recursive conversion. It copies only the
outer object and leaves nested tuple/`mappingproxy` values frozen. This can
either fail visibly when constructing `RunStartedEvent`, `WorkActivityEvent`,
`ToolCallEvent`, or `RunError`, or silently drop data when a recovery filter
checks only for `dict`.

The minimum regression coverage is two seams, not a test per event class:

- one runtime-contract test proving canonical frozen input serializes back to
  the same JSON value;
- one durable-resume test proving live and restored nested context agree,
  especially mentions, provider options, grants, and trigger evidence.

Large tool outputs and artifacts make JSON traversal non-trivial. Preserve
ordinary containers when no branch changes and copy only converted branches;
benchmark this only when profiling identifies event construction as a real
hot path. Do not trade checkpoint/event correctness for speculative speed.

## First Delta And Stream Batching

Measure these boundaries separately:

- user action -> admission;
- admission -> provider request sent;
- provider request -> first upstream byte/text/reasoning delta;
- upstream delta -> runtime event;
- runtime event -> client reducer;
- reducer -> paint;
- last provider output -> verified final answer.

Deliver the first meaningful preview/reasoning delta immediately. Coalesce
later tiny deltas on a short bounded cadence (roughly the 20-40ms class) so one
analysis does not create thousands of database writes, WebSocket messages, and
React updates.

- Do not delay the first visible delta to fill a batch.
- Batch subsequent deltas without changing text order.
- Persist bounded batches through the actor instead of synchronously writing
  every token-sized fragment.
- Keep final state/replay semantics; batching is not permission to drop the
  terminal answer or verification events.
- Preserve reduced event pressure across live and restored transcripts.
- Batch high-frequency run-timeline upserts and collapse consecutive Thinking
  items at the timeline owner. Keep causal order, stable row identity, and every
  terminal transition intact.
- Expose stable transcript snapshots to memoized streaming rows; avoid changing
  handler identity on each delta and remounting already settled work.

## Answer Preview And Completion

The live preview is the in-progress form of the same answer, not a parallel
message branch. It may stream before final verification, then be replaced or
reconciled with the finalized answer through one stable answer identity.

- Never clear the whole visible draft merely because one claim is uncertain.
- Do not leave a preview mounted after the final answer arrives.
- Finalization owns exactly one answer completion event.
- A completed structured-only answer (for example, a proposal or artifact
  reference with empty `plain_text`) still owns a durable model-visible
  user/assistant envelope. Persist a deterministic summary of server-owned
  reference IDs as typed response items on the canonical live path. Never
  synthesize missing typed history from legacy emitted events.
- A failed critic/verification dependency must not leave the run permanently
  active; apply the fail-soft policy in `citation-provenance.md`.

Event persistence has three outcomes: committed, explicitly rejected, and
unresolved. An explicitly rejected value/contract leaves the pending queue and
enters the shared failed-turn cleanup. Connection loss, cancellation, and
transient SQL failures retain source identities for reconciliation. A resumed
executor drains that queue before allocating new event sequences. An exact
append retry returns the original committed records so the canonical projector
can deliver once, including when the original commit acknowledgement was lost.
Do not retry the failed append from the exception cleanup itself.

## Context Compaction

Compaction is part of the durable intent, not a new user turn.

- Append the pinned Codex compact prompt to the original completed
  response-item history and current frontier; do not serialize that history
  into a second synthetic user message. Retain recent real user messages with
  Codex's UTF-8-safe 20,000-token shared budget.
- Normalize the compact request exactly like Codex prompt history: add an
  adjacent `aborted` output for a missing function-call result and remove an
  orphan function-call output. Do not maintain a second pending-item policy.
- Persist replacement history, the context checkpoint, and the durable intent
  frontier atomically before pruning earlier events.
- Replay only committed alias frontiers. A partial compaction attempt must not
  become resumable history.
- Carry forward the exact active user request as fixed model-visible input,
  outside the retained-message budget, together with the completed-work
  summary, unresolved work, model-visible evidence working set, and
  tool/permission state. The checkpoint capsule stores the request digest and
  Evidence/tool references, not a second copy of financial text or quantities.
  Keep the full Evidence ledger durable outside the prompt projection.
- Preserve provider continuation until the compaction checkpoint commits, then
  start one fresh provider chain from the replacement history; continuation
  identifiers from the superseded context window must not cross that boundary.
- Reuse the active provider model/reasoning options and the canonical streaming
  retry path. Do not install a compaction-only thinking mode, output cap, or
  second retry loop.
- Until the first compaction, strict schema-9 loop state owns the exact initial
  provider input. Persist the current window prefill with its provenance:
  replace an estimate with the first server-reported input count, then seed a
  new compacted window from the exact replacement history.
- A resumed provider receives one coherent continuation input; do not duplicate
  the original request or already-consumed tool result.
- Test mid-turn compaction with a provider/tool loop, not only a text-only turn.

## Tool And Working Row Invariants

- One logical tool call renders one row from preparation through result.
- Tool result status is derived from the typed invocation outcome. Do not infer
  execution, rollback, retryability, or publication from arbitrary output keys.
- Permission denial emits a blocked outcome with `execution_state=not_started`
  and `side_effect_state=none`; its provider payload remains the permission
  protocol response.
- A post-execution publication block leaves the row and audit trail explicit:
  the handler completed and write side effects may exist even though model/UI
  result publication was suppressed.
- Permission, continuation, retry, and hydration merge into that row.
- The newest active row is visible and animated; completed rows do not shimmer.
- Ordering follows causal event order, not asynchronous response arrival alone.
- A result cannot attach to the preceding tool because indexes shifted.
- Repeated preparation labels collapse by stable stage identity.
- Failure copy is attached to the owning row and the run can still finalize
  when the failure is non-fatal.
- A serial tool group expands automatically for the full active lifecycle, not
  merely while one child row happens to be running. Preserve an explicit user
  expand/collapse override and collapse only after group completion.

### `ask_user_question` contract

`ask_user_question` is the shared finite-choice clarification gate for Chat
skills (bookkeeping, budget goals/tiers, goals, travel, installments,
subscriptions), not a bookkeeping-only tool. Each question must ask one atomic
decision. Amount heuristics reject only bundled enumerations (comma/顿号 lists,
parenthetical multi-amount lists, explicit “these charges/这些消费” cues);
contextual dual numbers such as income vs current budget are allowed. Pairwise
A-vs-B amount choices remain allowed. Do not ask skill-required finite choices
in plain-text replies when this tool is mandated.

## Runtime Validation

For a runtime change, cover the smallest relevant set:

- frontier checkpoint round trip;
- retry without duplicate tool execution;
- provider continuation preservation;
- permission continuation on the same run;
- duplicate cumulative permission events after release/completion;
- actor rejection/cancellation trace cleanup;
- first-delta immediate delivery and bounded later batching;
- event JSON serialization;
- frozen checkpoint metadata restores mentions, provider options, grants, and
  trigger evidence without tuple/`mappingproxy` leakage;
- WebSocket live projection and reconnect replay;
- authoritative active-row reconciliation across replay/imported replicas;
- delayed, superseding, and reconnect read-cursor acknowledgements;
- live transcript versus history hydration parity;
- preview-to-final replacement;
- atomic compaction checkpoint/frontier commit, UTF-8 truncation, canonical
  provider-option replay, and provider-native synthesis;
- throttled timeline updates that preserve causal and terminal events;
- terminalization on verifier/provider failure.

For changes to long-run orchestration, finish with a real or fixture-backed
long analysis replay and inspect event counts, answer quality, evidence coverage,
row lifecycle, and restored output. A narrow event change needs only its
relevant live/replay coverage.
