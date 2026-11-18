# Vestry Loop runtime architecture

Status: active architecture

Commit review: verified through `fc17fae2` on 2026-08-07. The nine commits
after the previous documentation update (`bcde66e0`) changed generated tool
metadata, merchant matching, release versions/tests, and desktop release gates;
they did not change the runtime ownership graph or the invariants below.

Vestry's chat runtime is a framework-free, turn-owned execution loop. It does
not use LangGraph for control flow, streaming context, state reduction,
checkpointing, or recovery. The loop retains Vestry's domain-specific
attribution, permission, and durable-intent contracts while adopting proven
session-loop ownership patterns from mature open-source agents.

## Reference hierarchy

Architecture decisions were made against pinned source revisions, in this
priority order:

1. OpenAI Codex, revision
   [`65ae4c26`](https://github.com/openai/codex/tree/65ae4c26e088913176a50d6daeb742d00942caee),
   especially
   [`session/session.rs`](https://github.com/openai/codex/blob/65ae4c26e088913176a50d6daeb742d00942caee/codex-rs/core/src/session/session.rs),
   [`session/turn_context.rs`](https://github.com/openai/codex/blob/65ae4c26e088913176a50d6daeb742d00942caee/codex-rs/core/src/session/turn_context.rs),
   [`tasks/mod.rs`](https://github.com/openai/codex/blob/65ae4c26e088913176a50d6daeb742d00942caee/codex-rs/core/src/tasks/mod.rs),
   and the rollout recorder.
2. xAI grok-build, revision
   [`3af4d5d3`](https://github.com/xai-org/grok-build/tree/3af4d5d39897855bdcc74f23e690024a5dc05573),
   especially the session run loop, tool dispatch, terminal gate, prompt
   history, and compaction crates.
3. NousResearch Hermes Agent, revision
   [`8967e73e`](https://github.com/NousResearch/hermes-agent/tree/8967e73e67838c8a67cc412e9c8eb9d791cc1f20),
   especially native provider content, tool-result storage, session leases, and
   compression state.

The migration reuses ownership and lifecycle semantics. It does not copy source
syntax or introduce a compatibility facade around the previous graph.

### Context compaction parity

Context compaction is pinned separately to OpenAI Codex revision
[`70b46532`](https://github.com/openai/codex/tree/70b465323282e51b8843c6801b72359e6fa32e94).
The Python implementation is a semantic port of these exact source contracts:

- [`compact.rs`](https://github.com/openai/codex/blob/70b465323282e51b8843c6801b72359e6fa32e94/codex-rs/core/src/compact.rs):
  the compact prompt appended to the original provider history, summary
  prefix, newest-first user-message retention, first-boundary middle
  truncation, previous-summary filtering, summary-last replacement history,
  and mid-turn initial-context insertion boundary. Structured user content
  contributes its text; retained messages keep their source turn identity.
- [`context_manager/history.rs`](https://github.com/openai/codex/blob/70b465323282e51b8843c6801b72359e6fa32e94/codex-rs/core/src/context_manager/history.rs):
  local overflow recovery removes the oldest history item and its matching
  call/output, then normalizes and retries. It does not remove a whole adjacent
  sequence of otherwise complete tool batches.
- [`context_manager/normalize.rs`](https://github.com/openai/codex/blob/70b465323282e51b8843c6801b72359e6fa32e94/codex-rs/core/src/context_manager/normalize.rs):
  missing function-call outputs become an adjacent `aborted` output and orphan
  outputs are removed before the compact request is sent.
- [`context_window.rs`](https://github.com/openai/codex/blob/70b465323282e51b8843c6801b72359e6fa32e94/codex-rs/core/src/session/context_window.rs):
  provider-reported active-context usage takes precedence over a local prompt
  estimate, while the configured hard context limit remains independent.
- [`auto_compact_window.rs`](https://github.com/openai/codex/blob/70b465323282e51b8843c6801b72359e6fa32e94/codex-rs/core/src/state/auto_compact_window.rs):
  the first server-observed input count replaces the estimated prefill for the
  current compaction window; a newly compacted window starts with the exact
  replacement-history estimate.
- [`utils/string/src/truncate.rs`](https://github.com/openai/codex/blob/70b465323282e51b8843c6801b72359e6fa32e94/codex-rs/utils/string/src/truncate.rs):
  `ceil(UTF-8 bytes / 4)` token estimation and UTF-8-safe middle truncation.

Vestry uses Codex's local compaction path because its providers do not expose a
remote compact endpoint. Remote-compaction output rewriting is therefore not
mixed into the local summarizer path.

The first local summarization request receives the original normalized tool
outputs even when a local estimate exceeds the window. Only an explicit
context-limit response shrinks the request. Transport retries remain in the
existing streaming loop. The effective context window and automatic threshold
come directly from the pinned Codex metadata calculation; the active generation
output setting is not subtracted again from those limits.

Vestry adds only its product-owned boundaries: the immutable active user
request is integrity-bound to the durable turn contract; the full Evidence
ledger remains canonical while only current-run or explicitly projected refs
form the model working set; the exact initial provider input is retained in the
strict schema-13 loop frontier until the first compaction; and the private
durable frontier plus public context checkpoint commit in one database
transaction. Already-committed tool outputs are not copied into the replacement
prompt.

Canonical history replay joins the committed replacement window with the
completed run suffix exactly once. It matches the full checkpoint prefix before
allowing older source-turn identities, preserves accepted user steers, and still
requires the final message to match the committed answer document. Multiple
legal tool batches may be adjacent without an intervening assistant message.

Compaction capacity comes from exact provider/model metadata. Unknown or
private model IDs do not inherit a guessed window. The soft trigger is charged
to the compactable body after its fixed prefix; if the fixed system, active
request, tools, and evidence working set cannot fit the hard window, the run
fails before persisting another checkpoint.

## Runtime ownership

```text
SessionActor
  persistence + subscriber fan-out (single writer)
        |
        v
TurnCoordinator
  admission + tenant scopes + permission continuation
        |
        v
RunEventEmitter ------------------------+
  run id + gap-free sequence + terminal | single public event authority
        |                                |
        v                                |
VestryLoop                              |
  admission plan -> optional retrieval  |
  -> ModelToolLoop -> AnswerVerifier ----+
        |
        +-> durable intent frontier
        +-> exact-once tool execution ledger
        +-> active-branch transcript + context checkpoints
```

The fixed graph phases `planning` and `tool_execution` do not exist. Planning
and tool choice happen inside the dynamic provider loop. Retrieval is an
explicit service and is bypassed only by a fail-closed direct route.

## Non-negotiable invariants

1. **One event envelope owner.** Producers pass an event class and payload to
   `RunEventEmitter`; they never assign or rewrite `run_id`, `sequence`, or the
   event discriminator. One run has at most one start and one terminal event.
2. **One turn task.** Every admitted turn has a cancellable owner. Background
   prefetch, model calls, tools, and finalization cannot outlive it.
3. **Immutable step context.** Provider, route, retrieval snapshot, tool state,
   rollout identity, and emitter are carried by `TurnExecutionContext`; there is
   no opaque reducer metadata or ambient stream writer.
4. **One transcript truth.** Model history is rebuilt from committed
   `chat_run_events` on the active branch only. Current-session interactions are
   not injected a second time through semantic retrieval.
5. **Strict provider pairs.** A historical function call is visible only with
   its matching output and in provider order. Older completed tool payloads may
   be projected to their canonical user/final envelope to control cost and
   avoid stale tool-result reuse.
6. **Checkpoint before publication.** A permission request or resumable tool
   frontier becomes public only after its private recovery checkpoint commits.
7. **Exactly-once side effects.** The durable tool execution ledger, argument
   digest, lease, and committed result decide execute/replay/uncertain. A write
   is never blindly retried. Safe reads may be retried only under a new lease
   and are semantically deduplicated.
8. **Terminal barrier.** The terminal and canonical rollout commit precede
   subscriber delivery. No event may be emitted after a terminal.
9. **Verification annotates; it does not suppress an answer.** Draft text may
   be previewed, and every non-blank draft is published as one canonical
   `AnswerDocumentEvent`. Deterministic attribution verification lowers the
   affected claim confidence and emits explicit flags; compiler or verifier
   outages use the same typed answer adapter with an unverified fallback.
   Proposal anchors are reconciled against the complete server-owned proposal
   contract before publication, so missing, duplicate, or hallucinated anchors
   cannot fail the turn. Later post-hoc verification resolves the exact
   Generation-time proof closure from each cited evidence item's origin run and
   call; it never assumes every proof belongs to the answer's current
   interaction and never copies an older proof forward.

10. **Background ownership is explicit.** Title generation and shadow evaluation
    use the durable post-terminal accounting manifest. The knowledge wiki instead
    starts at root-session admission: `vestry/memories` owns its SQLite claims,
    leases, extraction, consolidation and six-hour success cooldown. It does not
    block foreground completion or use the retired interaction indexer.

### Evidence notifications

Live evidence delivery uses the existing immutable attribution record store as
a claim check. `EvidenceFrontierUpdatedEvent` carries an in-process snapshot
privately; serialized events contain only record counts, identity, revision,
causal call and proof readiness. The store commits the new records and event
atomically under the same run lifecycle lock used by checkpoints and terminals.
Checkpoint writers take that lock before their row lock.

Live and replayed messages resolve only the references they display through the
generated evidence API. Reads are bounded by the advertised frontier and the
authenticated owner's turn membership, including inherited fork turns. Native
coordinates and model handles share the canonical record resolver. Presentation
omits proof manifests and input operands; verification still follows their full
dependency closure. Previously saved inline events remain readable at the
history boundary, but new writers never serialize a copied evidence catalog.

This follows the [Claim Check pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/claim-check).
The [Codex tool-output contract at 1cc7e2361237ce7244430ee1d581c77f95c57ac8](https://github.com/openai/codex/blob/1cc7e2361237ce7244430ee1d581c77f95c57ac8/codex-rs/tools/src/tool_output.rs#L11)
similarly separates model output, diagnostic output, and host-only metadata; it
does not provide Vestry's financial proof protocol.

### Physical tool execution audit

The canonical tool journal answers whether a result may execute, replay, or
remain uncertain; it is not an execution counter. Every provider-visible call
therefore owns a UUID `attempt_id` and appends payload-free facts to
`rag_intent_tool_execution_attempts`:

```text
logical_admitted
  +-> deduplicated --------------------------------------> terminal
  +-> replay --------------------------------------------> terminal
  +-> uncertain -----------------------------------------> terminal
  +-> journal_claimed -> physical_started
                            +-> physical_completed -------> terminal
                            +-> physical_cancelled -------> terminal
                            +-> physical_failed ----------> terminal
```

`(user_id, session_id, run_id, attempt_id, stage)` is unique. Journal decisions
are appended in the same transaction as the canonical insert/update;
`physical_completed` is appended in the same transaction as result commit.
`physical_started` is committed before dispatch. Safe-read single-flight
followers keep their own provider call ID and point to the leader attempt with
`related_attempt_id`. The audit stores only tool name, argument digest,
semantic key, optional source revision, and lifecycle metadata—never raw
arguments or outputs. Production runtime credentials have `SELECT`/`INSERT`, not
`UPDATE`/`DELETE`, so acceptance results cannot be rewritten.

### Detached permission takeover

A user decision is an authoritative execution frontier, not a request to start
an unrelated async sequence. The permission row is claimed before the resume
stream opens; that same UUID then fences the intent row in one PostgreSQL
transaction:

```text
permission: pending -> resolved -> claimed(lease C)
                                      |
                                      | atomic takeover
                                      v
intent:     claimed(lease A) --------> claimed(lease C)
                                      |
                                      +-> paired heartbeat(C)
                                      +-> journal/tool dispatch(C)
```

The takeover may replace a still-live intent lease only while the matching
`(user, session, run, call, lease C)` permission claim is live. Ordinary intent
recovery is suppressed for any run with a non-terminal permission frontier.
Completion, release, and abandonment remain fenced by the claimed lease;
lease-less permission completion exists only as a reconciliation repair after
a canonical run terminal is already durable. A retryable failure releases the
frontier for recovery. A non-retryable failure abandons it. If a write crossed
`physical_started` before takeover but has no committed result, the next worker
returns `tool_execution_uncertain` and does not dispatch the handler again.

## Cost and latency controls

- Closed-set greetings bypass the classifier, retrieval, skill catalog,
  bookkeeping/goals/instructions, session transcript, and all tool schemas.
- Ambiguous turns retain the pre-existing combined route-and-skill prefetch.
  This is a frozen cost control, not a benefit attributed to the LangGraph
  removal.
- Agentic turns expose only request-scoped tools. The direct route exposes zero
  tools.
- When a request explicitly names canonical tool identifiers, admission emits
  only those tools plus the bounded search/dispatch/result-fetch protocol. The
  admitted name set is persisted in the durable frontier and its rendered
  schema is covered by the intent contract hash; a provider cannot execute a
  hidden direct tool by hallucinating its name during a later turn or resume.
- Retrieval never duplicates the canonical current-session transcript.
- Branch filtering happens at event-store read time, before checkpoint and
  provider projection.
- Context accounting measures the exact provider JSON, including tool arguments
  and outputs. Compaction cannot ignore the largest payload class.
- Independent tool calls retain conflict-aware parallel execution; provider
  outputs are restored to deterministic call order.
- Event persistence batches high-frequency deltas while structural events stay
  persist-before-deliver.

## Acceptance contract

The offline baseline under `benchmarks/vestry_loop/` characterizes payloads and
framework-local overhead only. It cannot substantiate cost or end-to-end
latency. Release acceptance uses paired live old/new runs and must demonstrate:

- the same GLM model, reasoning mode, fixture database, prompt cases, and
  transport on both arms;
- every physical provider attempt reconciled at terminal with explicit GLM
  usage and no retry, fallback, failed, cancelled, missing, or in-flight
  attempt in the measured sample;
- at least 5% calculated-cost improvement from provider-returned input, cached
  input, and output tokens, plus at least 5% P50/P90 end-to-end latency
  improvement, with 20% as the stretch target and no material P95 regression;
- zero sibling-branch sentinel leakage and zero duplicate mutations;
- fewer duplicate safe-read executions with no tool-selection or answer-quality
  regression;
- all auxiliary model calls, retries, fallbacks, and background extractors
  included in cost accounting.

GLM usage comes from the terminal `usage.prompt_tokens`,
`usage.prompt_tokens_details.cached_tokens`, and `usage.completion_tokens`
fields documented by
[Z.AI Chat Completion](https://docs.z.ai/api-reference/llm/chat-completion).
The report applies a manifest-frozen rate card from the
[official Z.AI pricing table](https://docs.z.ai/guides/overview/pricing) and
labels the result `calculated_cost`; it is not a provider invoice or billing
receipt. Reasoning tokens are a diagnostic subset of completion tokens and are
not charged a second time.

Latency and cost are measured on clean old/new runtimes. Any old-arm telemetry
overlay is used only for duplicate/exactly-once accounting because its awaited
append-only observations would otherwise bias latency against the old arm.

LangGraph package imports, graph state types, graph-named composition helpers,
and graph-specific tests are deletion-contract failures, not supported legacy
surfaces.

## Action continuation and clarification

Tool availability comes from the active tool pool and caller policy. A proposal,
clarification answer, empty response, or truncated response does not globally
disable tools. A successful proposal can publish its server-owned card directly;
accepted new user input continues with the same available capabilities. Empty
responses retry from the committed frontier. The existing provider-turn and
no-progress limits fail explicitly without manufacturing a final success answer.
The v13 startup migration removes both old tool-disable fields from live v12
frontiers while preserving execution and approval facts.

Clarification validates interaction shape and answer identity. Natural-language
keywords, numbers, and punctuation do not determine whether a question combines
decisions. Input rejection returns its field path, reason, and repair instruction
to the model unchanged by success/evidence projection. Rephrasing the same invalid
field is the same no-progress frontier; changing the invalid field or actually
executing work advances it. Clarification answers are not proposal/ledger receipts.

The final numeric/citation verifier does not prove that an action occurred. Its
UI states the checked scope. Real proposal references are reconciled from actual
tool results; the action authoring protocol requires proposal execution before
claiming a draft and successful approval/posting before claiming a ledger change.
