# Vestry Model Provider Adapters

Use this module when adding or changing an LLM provider, provider-aware product
default, model preference, or OpenAI-compatible private deployment. It records
the complete provider standard established during the Qwen3.6-27B and DeepSeek
V4 integrations and later model-routing ownership fixes.

## Contents

1. [Complete adaptation means full chain parity](#complete-adaptation-means-full-chain-parity)
2. [Provider isolation is a hard boundary](#provider-isolation-is-a-hard-boundary)
3. [Model routing and preference ownership](#model-routing-and-preference-ownership)
4. [Research and live-probe order](#research-and-live-probe-order)
5. [Chat Completions bridge contract](#chat-completions-bridge-contract)
6. [Reasoning and tool continuation](#reasoning-and-tool-continuation)
7. [Defensive compatibility](#defensive-compatibility)
8. [DeepSeek V4 production contract](#deepseek-v4-production-contract)
9. [BYOK usage accounting](#byok-usage-accounting)
10. [Qwen3.6 baseline](#qwen36-baseline)
11. [Private endpoint TLS](#private-endpoint-tls)
12. [Proportional validation](#proportional-validation)

## Complete Adaptation Means Full Chain Parity

Do not frame a requested provider integration as a first version, MVP, quick
adapter, or text-only compatibility layer when the user asks for parity with
GLM and DeepSeek. Complete adaptation covers every product seam used by the
existing first-class providers:

```text
configuration and credentials
  -> provider contract, registry, prewarm, and routing
  -> model catalog and Chat reasoning modes
  -> request/stream protocol adapter
  -> reasoning and tool continuation state
  -> ModelToolLoop retry and runtime events
  -> usage and latency telemetry
  -> preferences API and generated contracts
  -> Chat model picker and provider-key settings
  -> targeted regression checks
  -> real endpoint replay
```

Audit every seam before declaring parity. A successful one-shot text request
does not prove tool use, continuation, streaming, user-managed credentials,
history restoration, or frontend selection.

When the user names a reference provider, reading this workflow is not a
substitute for reading the reference implementation. For DeepSeek work that
must match GLM, read the current `glm_responses.py`, its targeted tests,
provider registry/routing, `ModelToolLoop`, usage accounting, and the current
dirty DeepSeek diff before designing or editing. Build an explicit parity
matrix and account for every behavioral difference. Do not infer the reference
contract from this companion module alone.

Treat "complete", "fully aligned", and "do not make a first version" as hard
scope constraints. Do not deliberately omit background/non-stream callers,
usage accounting, migrations, retries, generated contracts, or live-runtime
verification and label the remainder an initial implementation.

When the repository contains an in-progress adapter for another provider, use
its corrected diff as a failure checklist. Read the current dirty source rather
than `HEAD`; user fixes may encode newly discovered bugs. Transfer invariants,
not provider-specific code or accidental behavior.

## Provider Isolation Is A Hard Boundary

Every first-class provider owns a new provider-specific client and adapter
file. Qwen logic must live in Qwen files; do not put it in, import it from, or
inherit it from `deepseek_responses.py` merely because both expose an
OpenAI-compatible endpoint.

Shared, genuinely provider-neutral behavior belongs in an existing neutral
contract or a deliberately extracted shared module. Do not create a shared
abstraction until at least two implementations demonstrate the same invariant
without provider-specific conditionals.

Before closeout, search the reference provider's files for the new provider
name. A Qwen integration should leave no `qwen` branches in DeepSeek-specific
files. Preserve all pre-existing DeepSeek dirty hunks unless the user explicitly
requests changes to them.

Frontend brand artwork is part of the model-picker integration only. Add or
change a provider SVG when the picker needs the official brand mark; do not
generate unrelated provider illustrations or treat visual assets as part of
the protocol adapter.

## Model Routing And Preference Ownership

Resolve one canonical model binding across product defaults, environment
overrides, stored preferences, onboarding, background workers, and UI.

```text
scoped environment override -> stored setting -> provider-aware catalog default
  -> canonical binding {provider, model, mode, provenance}
```

- Preserve supported legacy overrides only in their documented scope, including
  GLM-specific variables and `TRANSACTION_PARSE_MODEL`. Do not let one legacy
  value silently become the default for unrelated providers or surfaces.
- Propagate canonical `binding.mode` through the resolver, preferences API,
  onboarding, CSV review, transaction parsing defaults, and memory extraction.
  Do not reconstruct effort/reasoning mode independently in each consumer.
- Reset means remove the user override and resolve back to the current catalog
  default. Return accurate provenance such as `override`, `settings`, or
  `catalog`; do not present reset as a hard-coded model choice.
- Long-lived/background components resolve their model at invocation time.
  Construction must not capture a removed/static model property that makes
  preference changes invisible until process restart.
- Keep provider-specific protocol quirks inside adapters while central routing
  owns precedence and provenance. Do not duplicate routing branches in Chat,
  Automations, CSV, transaction parsing, and memory extraction.
- Refresh API/generated contracts and test both backend resolution and each
  user-visible consumer when the binding shape or provenance changes.

## Research And Live-Probe Order

Use this order:

1. Read the provider's official model card/API documentation and the primary
   source or documentation of the serving engine.
2. Search the provider and serving-engine issue trackers for current streaming,
   reasoning-parser, tool-parser, continuation, cache, and empty-output defects.
3. Inspect the repository's current provider clients and the user's dirty
   reference-provider fixes.
4. Before broad implementation, probe the supplied endpoint with `/models`, a
   direct non-streaming completion, and a small stream.
5. After the adapter exists, replay a native tool call and the following tool
   result continuation through the adapter.

If the user explicitly asks for broad community research, search beyond the
first issue and compare reports by model/version, endpoint, finish reason,
streaming mode, and serving engine. Record the primary issue that justifies
each workaround. For DeepSeek, official API documentation owns supported
limits and retry semantics, while the official repository issue tracker is the
primary source for model-output defects.

Official documentation owns supported parameters and recommended deployment.
Primary GitHub issues establish known implementation defects. Community
workarounds are evidence, not a reason to override official sampling or add an
unbounded heuristic.

Never print, log, commit, or place a supplied API key in a test fixture. Load it
from an authorized credential scope or ignored local configuration. Redact
authorization headers and sensitive prompts from diagnostic output.

## Chat Completions Bridge Contract

A private OpenAI-compatible server may expose only
`/v1/chat/completions`, while Vestry consumes Responses-style events. The
provider client owns this translation:

- decode SSE frames across arbitrary HTTP chunk boundaries;
- emit the first meaningful text or reasoning delta immediately;
- normalize provider usage according to its accounting contract; missing usage
  is non-fatal only for providers without strict cost receipts;
- assemble fragmented native tool-call IDs, names, and JSON arguments by
  index, including parallel calls;
- validate tool names against the request's declared tool set;
- emit stable `ResponseToolCall` and terminal `ResponseCompleted` events;
- return a deep-copied, JSON-compatible continuation state;
- commit conversation state only after a structurally valid terminal result;
- preserve prior state when a request or stream fails.

Do not treat HTTP 200 as a successful provider turn when it contains only
reasoning, malformed tool markup, an undeclared tool, or no final content.
Raise a retryable protocol error before committing the conversation. The
runtime's bounded provider retry must retract any streamed draft/reasoning
window without replaying an already committed tool.

Non-streaming and streaming paths must enforce the same terminal validity and
tool whitelist. Otherwise background/title/automation callers can silently
accept a result that Chat correctly rejects.

## Reasoning And Tool Continuation

For interleaved-thinking providers, replay the exact assistant message needed
by the server:

```text
assistant reasoning + assistant tool_calls
  -> tool result with the original call_id
  -> next assistant turn
```

Do not discard the assistant reasoning before a tool result. Do not convert
`reasoning_content` to `reasoning`, or the reverse, unconditionally. Different
OpenAI-compatible engines use different field names; remember the field
actually returned on that response and replay the same field.

Preserve exact tool-call IDs and argument JSON. Continuation state must support
another client/process instance rather than depending only on an in-memory
response ID. Tool result replay must not duplicate the originating user input
or a previously consumed tool output.

## Defensive Compatibility

Known Qwen/vLLM failure modes justify bounded client-side defenses:

- Some streaming builds put direct-mode final text in `delta.reasoning` while
  leaving `delta.content` empty. When thinking is explicitly disabled, route
  that channel to visible text.
- Tool parsers may leak raw `<tool_call>` JSON or XML through content or
  reasoning. Recover only complete, well-formed calls whose names are in the
  declared tool set and whose arguments decode to a JSON object.
- Raw and native versions of the same call may appear together. Deduplicate by
  canonical tool name and arguments while preserving genuinely repeated or
  parallel calls.
- Reject or suppress malformed/unknown raw tool markup. Never display it as a
  normal answer and never execute an undeclared tool.
- Empty tool calls, reasoning-only completions, and streams with no visible
  answer or valid tool call are retryable incomplete generations.
- vLLM reasoning parsing can leak `</think>` when streaming with custom stop
  sequences. Do not forward a custom `stop` in Qwen thinking mode; the model's
  chat template owns termination. Direct mode may still use an explicit stop.

Do not add an arbitrary short reasoning cap or client-side n-gram loop breaker
as a default. Those heuristics can truncate valid analysis. Prefer the serving
engine's supported thinking budget, total timeout, and output-token ceiling;
keep them configurable and verify endpoint support before enabling them.

Primary defect references:

- Qwen tool-loop reasoning preservation:
  <https://github.com/QwenLM/Qwen3.6/issues/26>
- Qwen empty tool-call completion:
  <https://github.com/QwenLM/Qwen3.6/issues/150>
- vLLM raw streamed tool markup:
  <https://github.com/vllm-project/vllm/issues/31871>
- vLLM direct answer incorrectly routed to reasoning:
  <https://github.com/vllm-project/vllm/issues/40816>
- vLLM `</think>` leakage with streaming stop sequences:
  <https://github.com/vllm-project/vllm/issues/38789>

## DeepSeek V4 Production Contract

DeepSeek is BYOK in the local-first desktop app. Resolve the encrypted
actor-scoped credential at request time, never package a shared provider key,
and use a process-level key only for unbound development scripts. Never expose
provider keys in logs, tests, exception text, or live-probe output.

Use these primary references before changing the contract:

- Responses API: <https://api-docs.deepseek.com/guides/responses_api/>
- V4 native Responses announcement:
  <https://api-docs.deepseek.com/news/news260813/>
- Official Codex integration:
  <https://api-docs.deepseek.com/quick_start/agent_integrations/codex/>
- Error Codes: <https://api-docs.deepseek.com/quick_start/error_codes/>

OpenAI Codex has no DeepSeek-specific transport adapter. Its provider boundary
accepts only the Responses wire API; custom providers contribute endpoint,
authentication, retry capabilities, and a model catalog describing supported
reasoning levels and context/tool metadata. DeepSeek works in Codex because the
provider now implements that canonical protocol, not because Codex recovers
Chat messages or DSML. Preserve the same separation in Vestry: protocol quirks
stay in this adapter, while tool execution, commentary classification, final
answer publication, verification, and persistence stay in the shared runtime.

### First-class runtime and evidence parity

Call `POST /responses` directly. Do not translate canonical Responses input into
Chat messages, parse `choices[].delta`, wait for `[DONE]`, or recover provider
control syntax from assistant prose. Consume semantic SSE event types and map
reasoning text, output text, function calls, web-search activity, and terminal
response snapshots into Vestry's existing Responses runtime types. Vestry does
not declare a DeepSeek custom tool; an unsolicited custom-tool event is a
protocol violation and fails closed.

The DeepSeek Responses API is stateless. Do not send `previous_response_id`,
`conversation`, or `store`. Durable continuation stores the exact request input
plus the provider's authoritative `response.output` items, then replays those
items with the next tool output. The native Responses cutover is complete:
DeepSeek continuation state is schema v3 only, and the runtime must pass that
durable state explicitly when resuming a prior response. The adapter must not
read v1/v2 Chat checkpoints or maintain a process-local continuation cache as a
second source of truth. The 2026-08-16 checkpoint audit found no active or
pending local frontier that depended on the removed Chat checkpoint formats.

DeepSeek's native protocol does not define Codex's `phase` extension. Ignore
any phase-like field on DeepSeek message items for runtime routing. When no
wire tool is advertised, phase-less text is the final-answer candidate and can
stream immediately. When wire tools are advertised, keep phase-less text
uncommitted until the provider terminal: a typed tool or native-search event
classifies it as commentary, while a zero-call terminal commits the provider
continuation and enters the one bounded final-synthesis turn. That closeout
retains the declarations required by the stateless Responses transcript, sends
`tool_choice="none"`, disables execution, and streams its first accepted delta
as the sole canonical final item. The first draft is never published or added
to rollout items. Never route a tool preamble into the canonical final answer
or publish a terminal-sized draft burst merely because the provider now uses
the Responses endpoint.

DeepSeek does not get a provider-specific citation shortcut. Its tool calls
must enter the same `ModelToolLoop` tool-result, evidence-catalog,
`AnswerVerifier`, canonical answer publication, persistence, WebSocket, and
history-hydration path as GLM. If a DeepSeek answer has zero evidence, trace
whether the required read tool ran and whether its typed evidence survived
those shared boundaries; do not fabricate citations from answer prose or patch
only the renderer.

Strict platform accounting makes usage part of terminal validity. A completed
DeepSeek response without trustworthy input/output token usage fails closed and
is retained as uncertain; it must not be retried automatically because the
first provider charge cannot be reconciled. Terminal finish reasons must also
be handled before answer publication, as described below.

### Native tool calls are authoritative

Project Vestry's canonical function declarations directly into Responses tool
objects. Assemble `response.function_call_arguments.delta` only for streaming
display state; prefer the authoritative arguments from the corresponding
`done` event or `response.output` item before execution. Preserve provider call
IDs and output indices. Native web search uses its own semantic events. Never
coerce a custom-tool item or custom input into function-call JSON.

Project the provider capability subset before hashing and sending the snapshot:
DeepSeek receives only Vestry function declarations and native web search. Do
not advertise custom tools or ignored built-ins such as code interpreter,
computer use, file search, or MCP. If DeepSeek nevertheless emits a
`custom_tool_call` or custom-input event, fail at the adapter protocol boundary;
do not ignore it, translate it to `ResponseToolCall`, or recover it from DSML.

DeepSeek documents `parallel_tool_calls` and `max_tool_calls` as ignored and
does not support `include`, so its adapter must not place those fields on the
wire. Vestry still owns the user-visible execution contract: the shared
`ModelToolLoop` enforces the tool-call budget locally and projects
`parallel_tool_calls=false` into a concurrency limit of one on the existing
`ToolSchedulerV2`. Providers that honor the request-side flag may generate one
call and reason again before the next; DeepSeek may emit several calls in one
turn, but their handlers must never overlap. Do not add a DeepSeek scheduler or
claim that local serialization changes the provider's generation behavior.

There is no DSML plain-text tool recovery on this path. Never parse or execute
DSML-shaped text to compensate for a missing native tool event. A reserved
DeepSeek DSML `tool_calls` control prefix leaking at the start of a terminal
candidate (after optional Unicode whitespace) invalidates that candidate: enter
the one bounded shared final-synthesis turn when it has not already been used,
then retract and fail closed if the provider leaks it during that closeout.
Empty, incomplete, DSML-leaking, or otherwise invalid closeout output never
earns a third request. This integrity rule is DeepSeek-scoped; ordinary DSML
mentions and literal marker text from other providers remain text.

DeepSeek V4's stable model IDs may roll to dated provider versions without an
ID change (for example V4 Pro 0813). Vestry's Flash product profile now binds
to `deepseek-v4-flash-vision-exp`, the provider's Flash-equivalent multimodal
model; the canonical product mode ids are
`deepseek-v4-flash-vision-exp-effort-*`. No runtime alias for the retired
text-only Flash id remains. Keep Pro on `deepseek-v4-pro`. Canonical thinking
efforts are `low`, `high`, and `max`. Runtime requests reject
`none`, `medium`, `xhigh`, and
`thinking=false`; the completed storage cutover maps their persisted meanings
to `low` or `high` before the canonical runtime reads them. Automation writes
persist one matching provider/model/`options.mode` triple; dispatch accepts only
that canonical mode and durably fails stale, missing, or cross-provider config
instead of applying the lenient UI preference fallback.

### Native structured output

Forward canonical `text.format` to the Responses endpoint, including native
`json_schema`. Do not inject a duplicate schema prompt, downgrade it to legacy
`response_format`, or validate/retry inside the provider adapter. Schema
validation that belongs to a caller's domain stays at that caller boundary.

### Tool schema capacity and strict-mode audit

DeepSeek accepts at most 128 functions. Enforce that count before creating a
provider usage attempt. Also serialize the actual request declarations and
enforce a configurable UTF-8 byte budget; tool failures correlate with total
context/schema size, not only function count.

Log bounded dimensions sufficient to measure the deployment:

- tool count;
- serialized schema bytes and configured budget;
- native Responses wire format.

Do not prune tools with a guessing heuristic merely to fit the budget;
relevance selection belongs at a tested capability-assembly layer, and budget
overflow should fail before a billable request.

### Structured errors and terminal completion

Do not collapse provider failures into string-only `RuntimeError`s. A
DeepSeek HTTP error carries:

- HTTP status;
- structured provider error code;
- provider request ID;
- parsed `Retry-After`;
- an explicit retryable flag;
- a whitespace-normalized, secret-redacted message.

Retry only the documented transient HTTP statuses `429`, `500`, and `503`.
Bound retained error bodies before decoding or logging them. Never retry a
missing-usage completion: Vestry cannot safely create a strict Credit receipt
or know whether another paid request would double-charge.

Consume `response.completed`, `response.incomplete`, and `response.failed` as
the only successful stream terminal boundaries; DeepSeek does not emit
`[DONE]`. Map incomplete `max_output_tokens` to the runtime's `length` finish
reason. A semantic failed response records any included usage before raising.
The runtime must retract any optimistic draft before retry or final failure,
and it must not publish a failed completion as an answer.

### DeepSeek V4 output budget and final closeout

DeepSeek V4 thinking and visible content share the request's output ceiling.
The platform supports up to 384K output tokens, but that capability ceiling is
not the normal Chat default. Vestry uses a configurable 32,768-token output
budget for thinking turns; the generic 4,096-token runtime default is too small
for V4 Pro High and can be consumed entirely by reasoning output.

When a DeepSeek turn reaches the output limit with reasoning but no answer or
tool call, preserve the existing provider continuation and enter the shared
text-only final-synthesis path. The shared closeout preserves the canonical tool
declarations needed to replay Responses history but sends `tool_choice="none"`
and disables runtime execution. It does not select a provider-specific reasoning
mode or mutate the original provider options. Do not retry the same request,
create a second continuation/evidence path, or treat the provider's 384K
capability limit as the production default. Keep `finish_reason` in terminal
telemetry so repeated truncation remains diagnosable.

The invariant is broader than truncation: a successful provider terminal with
neither a user-facing message nor a tool call is not a completed agent turn.
Run one bounded, tool-free closeout on the committed frontier, including for a
fully empty response after tool results. If that closeout is also empty, fail
the turn explicitly instead of emitting a completed event without answer text
or looping through repeated synthetic nudges.

## BYOK usage accounting

BYOK changes credential ownership, not usage observability. GLM, DeepSeek, and
Voyage still record provider usage attempts and immutable shadow-Credit
receipts so users can inspect token and estimated-cost history. Shadow Credits
are informational and are not deducted from the user.

For DeepSeek, resolve the current actor's encrypted key before network I/O,
keep a stable telemetry account identity, finalize successful attempts
atomically with `ai_usage_events` and `credit_cost_receipts`, and retain
ambiguous failures as `uncertain`. Provider statement reconciliation must not
be presented as Vestry paying the user's BYOK provider bill.

Schema changes must cover all provider allowlist constraints:

```text
provider_usage_attempts.ck_provider_attempt_provider
credit_cost_receipts.ck_credit_receipt_provider
provider_billing_statements.ck_provider_statement_provider
```

The DeepSeek rollout migration is `20260725_0068`. A Python source change or
Uvicorn hot reload does not run Alembic. Under `just vestry`, migrations run
only when the Electron desktop sidecar starts. When runtime code accepts a
provider but an insert hits an old check constraint:

1. inspect the real sidecar log and embedded database, not Docker;
2. query the actual `alembic_version` and `pg_get_constraintdef` values;
3. distinguish a pending migration from an already-applied migration whose
   file was later edited;
4. apply a pending checked-in migration through the real local DSN, or create a
   new forward repair revision if the old revision is already recorded;
5. verify all three constraint definitions and perform an insert inside a
   transaction followed by rollback.

Do not claim success from the migration log alone. Prove the active
`vestry_ledger` database has the expected revision and definitions.

An authorized live Credit probe must bind the same real Chat actor and a valid
usage scenario. A standalone probe without user context can be correctly
rejected by `ai_usage_events` RLS after the provider has already billed the
request, leaving an `uncertain` attempt. Do not delete or disguise that audit
fact. For the successful probe, verify:

```text
adapter emits the expected tool call
  -> ResponseCompleted reports usage
  -> provider_usage_attempts.status = finalized
  -> matching credit_cost_receipts row exists
```

## Qwen3.6 Baseline

For Qwen3.6, use the official model card as the default contract:

<https://huggingface.co/Qwen/Qwen3.6-27B/blob/main/README.md>

Request behavior:

- Use `chat_template_kwargs.enable_thinking`; `/think` and `/nothink` are not
  the supported switch for Qwen3.6.
- Enable `preserve_thinking` for Vestry's agent/tool scenarios. Qwen documents
  this as improving decision consistency, reducing redundant reasoning, and
  potentially improving KV-cache utilization.
- General thinking sampling:
  `temperature=1.0`, `top_p=0.95`, `top_k=20`, `min_p=0.0`,
  `presence_penalty=0.0`, `repetition_penalty=1.0`.
- Precise coding sampling, when the owning task route explicitly selects it:
  use `temperature=0.6` with the same remaining thinking parameters.
- Direct sampling:
  `temperature=0.7`, `top_p=0.8`, `top_k=20`, `min_p=0.0`,
  `presence_penalty=1.5`, `repetition_penalty=1.0`.
- Keep the direct output ceiling at 32,768 by default. Qwen's documented
  thinking example uses up to 81,920 output tokens; expose that ceiling through
  configuration rather than hard-coding an unchangeable runtime limit.
- Do not invent low/medium/max quality labels when the model/API does not
  implement those effort levels. Vestry exposes direct/off and thinking/high.

Recommended serving baselines:

- vLLM `>=0.19.0` with `--reasoning-parser qwen3`,
  `--enable-auto-tool-choice`, and `--tool-call-parser qwen3_coder`.
- SGLang `>=0.5.10` with `--reasoning-parser qwen3` and
  `--tool-call-parser qwen3_coder`.
- Qwen3.6 has a native 262,144-token context. Qwen advises keeping at least
  128K when reducing context for memory pressure so complex thinking is not
  disproportionately impaired.
- Resolve context metadata only for an exact published model id. For a private
  deployment with a different served window, set
  `QWEN_CONTEXT_WINDOW_OVERRIDE` explicitly; the override applies only to the
  configured default Qwen model and must remain within 8,192–2,000,000 tokens.
  Unknown model ids without an explicit override must not inherit a guessed
  public-model capacity.

The July 25 live replay against the supplied `Qwen3.6-27B` deployment proved:

- non-streaming direct response;
- streaming native tool selection with valid JSON arguments;
- exact tool-call ID continuation through a tool result;
- a final visible answer after continuation.

That one replay is compatibility evidence, not a throughput SLA or a proof of
all production concurrency/load behavior.

## Private Endpoint TLS

TLS has separate network, identity, and API layers:

```text
connect to configured host:port
  -> validate the server certificate identity and issuer
  -> send the authenticated API request
```

A certificate naming a different IP does not mean that IP will rotate, and it
is not the network destination. Connectivity depends on the configured endpoint
remaining reachable; certificate validation depends on the presented
certificate matching that endpoint and chaining to a trusted issuer.

For the July 25 partner deployment, Vestry connected to
`36.134.172.6:5443`, while the server presented a self-signed certificate
identifying `36.134.169.35`. With verification enabled, the connection fails
because the issuer is untrusted and the identity does not match. Changing or
losing `36.134.169.35` alone does not break the network connection; changing,
closing, or firewalling `36.134.172.6:5443` does.

The local diagnostic workaround is an explicit ignored configuration:

```text
QWEN_VERIFY_SSL=false
```

Never silently fall back to insecure TLS in code and never make disabled
verification the production default. Log that verification is disabled
without logging credentials. A process that already constructed its provider
client must restart or reload configuration.

Long-term options, in preferred order:

1. Put the service behind a stable DNS name and install a trusted certificate
   whose SAN matches that name.
2. Issue a certificate whose SAN matches the stable endpoint IP.
3. For a private PKI, configure `QWEN_TLS_CA_BUNDLE` with the trusted internal
   CA and keep verification enabled.

Ask the provider operator whether the host and port are the stable service
entry point and why the presented certificate identifies a different address.
Do not infer endpoint rotation merely from the certificate mismatch.

## Proportional Validation

“No redundant TDD” remains a hard preference. Cover materially different
protocol seams, not every helper branch:

- official direct-mode request parameters and non-stream response;
- reasoning plus fragmented native tool call plus exact continuation;
- one direct-mode misrouted-reasoning regression;
- one raw fragmented tool-call recovery/deduplication regression;
- for DeepSeek, semantic Responses SSE plus one native tool-result continuation;
- for DeepSeek structured output, one native non-stream `text.format` request;
- structured HTTP retry metadata and a provider-level retry cap;
- platform Credit migration constraints and one real finalized receipt;
- one reasoning-only/empty terminal result rejected as retryable;
- provider registry/routing/mode resolution;
- environment/settings/catalog precedence, reset provenance, and invocation-time
  background model resolution;
- model-picker and credential-setting integration.

For a provider protocol change, run one authorized live probe through the
affected direct/streaming/tool-continuation paths. A DeepSeek probe additionally verifies
usage plus Credit finalization under the real actor. Do not run a full
repository suite or build by habit. Follow the main skill's
no-autonomous-build rule and report unrelated existing failures separately.
