# Session-Derived Decision Precedence

This is a compact provenance ledger for reusable decisions consolidated from
the restored July 21-25, 2026 Vestry sessions. It is not a task transcript.
When two rules conflict, the later decision below is authoritative unless the
current user says otherwise.

## Contents

1. [July 21, 2026](#july-21-2026)
2. [July 22, 2026](#july-22-2026)
3. [July 25, 2026](#july-25-2026)
4. [Superseded conclusions at a glance](#superseded-conclusions-at-a-glance)

## July 21, 2026

### 11:24-13:35 — First-visible latency and runtime ownership

- Do not assume a 31k/52k-character prompt is the primary latency bottleneck.
  Measure provider TTFT, connection setup, server-side delay, event handling,
  and renderer timing separately.
- Use Codex/Grok Build source as a concrete reference for first-delta delivery,
  short stream batching, background persistence, and replay semantics.
- Render truthful pre-provider preparation in the Working chain; the first
  visible state need not wait for model reasoning.
- Actor rejection and interruption must close latency traces and terminalize
  rows; no leaked trace or indefinite shimmer.

### 13:38-15:46 — Citation pipeline and long single-intent execution

- Stop adding prompt/regex patches when attribution contracts are internally
  impossible or fail-closed too broadly.
- Accuracy, professional answer quality, user experience, and stable long
  analysis are one product objective.
- Verification failure is claim-local: preserve the answer, lower confidence,
  or repair the affected marker. Do not clear and fully rewrite the draft for
  every localized failure.
- A single user request may contain a long provider/tool/verification loop. It
  is one durable intent, not a series of independent conversations.
- Ordinary frontiers need checkpoints, continuation-safe retry, idempotent
  tools, and recoverability—not only the permission-pause path.

### 15:54 — GLM latency correction

- **Supersedes:** “GLM provider has an unavoidable 5-7 second TTFT floor.”
- Same-account tests showed substantial TTFT variance and sub-three-second
  responses; diagnose connection reuse, provider variance, model choice, and
  request shape with controlled benchmarks.
- **Supersedes:** treating prompt length as the default cause without a
  controlled comparison.

### 16:34-17:31 — Real runtime replay and event pressure

- Validate with the Electron-selected actor/ledger and the real Vestry runtime,
  or with a backend request that exercises the same chain.
- Inspect answer quality and citation coverage after the fix.
- Coalesce excessively granular reasoning and preview deltas; do not create
  thousands of persisted/transient updates for one ordinary analysis.
- Fix compaction, derived formula evidence, and event semantics at their owners
  instead of hiding pressure in the frontend.

### 17:45-21:17 — Financial-tool normalization

- Use one `FinancialAnalysisScope` for every contributing financial tool.
- Name ratio and percentage fields explicitly; ambiguous `savings_rate`
  compatibility fields are unsafe.
- Use typed states instead of 999/9999 runway sentinels or numeric zero for
  unavailable information.
- Reuse one duplicate-transaction definition across SQL and non-SQL paths.
- Every source number needs a valid locator, unit, scope, revision, and
  evidence path through runtime serialization.
- A code-review pass follows a substantial implementation and reports semantic
  risks even when existing tests pass.

### 19:06-21:13 — Working timeline and Chat presentation

- Show memory, skill discovery, context assembly, verification preparation,
  and other real pre-model stages in the Working chain.
- Live answer preview belongs in the answer surface. Do not create a separate
  unrelated transcript branch merely because content is not finalized.
- Final content may replace the preview, and evidence counts/verified values
  update live, but draft and final use the same rendering language.
- Tool rows require stable identity and explicit lifecycle; no duplicate
  preparation row, shifted result, stale shimmer, or newest row left inactive.
- Headings and table quantities participate in citation rendering; they are
  not exceptions to the evidence contract.

### 21:23-21:46 — Evidence UI decisions

- Humanize stable calculation metadata into separate property rows.
- Remove `Expense:` prefixes from category names.
- Use semantic icons and vertically center icons with text.
- Evidence L2 has no repeated title and no `Properties` subtitle.
- Category is an ordinary `#` property row, not its own region.
- Add a small gap after the circular evidence count.
- Evidence L2 pills use the compact local size; label-less flyouts use
  symmetric `pt-1 pb-1`.
- Budget-category L1 shows the category name with a muted period; do not repeat
  the period in L2.
- Transaction L1 omits the redundant Expense pill, native `title` tooltip,
  currency picker, and More-options menu. Amount uses `MoneyParts`.

### 21:47-21:50 — Local-first enrichment

- Initial deepscan must return local financial data without waiting for
  historical market drawdown.
- `asyncio.to_thread()` plus immediate `await` is a background thread, not a
  background product task; the HTTP request remains blocked.
- External enrichment needs strict timeout, fallback, cache/update lifecycle,
  and request deduplication across Toolbar and Overview.

### 22:23-22:29 — Citation verification animation

- Performance work must preserve visual animation behavior unless the user
  requests a visual change.
- **Supersedes:** the attempted Framer-Motion-to-CSS animation rewrite.
- Final decision was to roll that rewrite back. Future optimization begins
  from measurement, render isolation, and state-churn reduction; it does not
  silently alter timing, path, repetitions, easing, or appearance.

### 22:58-23:21 — Draft parity and citation skill loading

- Draft and final answer must render through the same Markdown/table/typography
  and citation primitives; improve perceived streaming without creating a
  second visual dialect.
- Missing amount citations are an attribution-contract problem, not evidence
  that prompt-prefix cache reused an old answer.
- Provider cached input is prefix-computation reuse, not response reuse.
- `fact-citation` is an always-loaded, server-enforced protocol. It is excluded
  from discovery/recommendation UI and counts, but its full current contract is
  present for synthesis.

## July 22, 2026

### 00:05-00:11 — Budget tool authority

- For Electron issues, inspect Electron's sidecar and embedded database; do not
  substitute the repository Docker database.
- A ToolDef extractor declaration is not evidence materialization by itself.
  The executed handler must attach/return evidence before `evidence_only`
  projection or the model may receive an empty result.
- Budget needs explicit availability, effective period, `as_of`, source type,
  scope fingerprint, validated response shape, and dimensionally valid
  formulas.
- Keep the model view compact while retaining full evidence in the ledger;
  blindly sending every category/tag fact is not a professional fix.

### 01:39 — Computer-use boundary

- Computer Use was technically verified, but technical availability does not
  grant permission. The current-turn explicit-authorization rule in
  `SKILL.md` remains authoritative.

## July 25, 2026

### 12:30-13:10 — Qwen quantity attribution and single evidence path

- Fix missing numeric markers at the existing attribution compiler boundary,
  not by adding another tool, evidence ledger, recovery graph, publication
  path, or model-only prompt obligation.
- `AttributionRunSnapshot` remains the sole canonical evidence source.
  Deterministic repair may convert a provider-written bare quantity into an
  existing current-run handle only when decimal identity, unit, and scope make
  the match safe.
- Preserve the recently added repeated-number citation behavior. A later copy
  may reuse an established value binding when no conflicting scope is named;
  an explicit different entity/category/account scope prevents reuse even when
  the number is identical.
- Do not duplicate tool evidence into a bounded
  `<evidence-authoring-closure>` alias/value catalog. Truncating such a catalog
  while calling the tool frontier complete creates both redundancy and false
  completeness.
- Reuse the existing claim assessment and confidence publication standard:
  ambiguous authoring remains visible with lower confidence and reason codes.
  Whole-answer blocking is reserved for genuine evidence/source/graph
  integrity corruption.
- Treat correctness, professional answer quality, and user experience as one
  contract. Do not replace useful financial values with ellipses merely because
  a provider omitted or malformed a marker when deterministic local repair is
  possible.
- Use proportional regression coverage: one production-seam Qwen-style
  quantity test plus materially distinct scope/reuse coverage. Do not add
  redundant helper-by-helper TDD.
- Review existing behavior and recent commits before changing it. Optimize a
  valid recent fix compatibly instead of reverting it while addressing a new
  case.

## Superseded Conclusions At A Glance

- GLM 5-7s is a hard lower bound -> superseded by controlled TTFT evidence.
- Prompt size is the default latency cause -> superseded by boundary-specific
  measurement.
- Any verification failure should destroy/rewrite the answer -> superseded by
  claim-local fail-soft handling.
- Moving sync work to `to_thread` makes the request non-blocking -> superseded
  by explicit background-task ownership.
- CSS animation replacement is the accepted citation-performance fix ->
  superseded by rollback.
- Provider cache explains repeated/missing citation output -> superseded; cache
  is prefix computation reuse.
- Docker ledger data represents Electron -> superseded; trace Electron's own
  sidecar and embedded database.
- Provider-authored `[value:…]` syntax is the only way to obtain a valid
  quantity binding -> superseded by deterministic repair at the existing
  compiler seam when canonical identity is unique.
- Systemic missing-marker coverage should block the whole answer -> superseded
  by the existing claim-local confidence publication contract unless canonical
  evidence integrity itself is corrupted.
- A duplicated bounded alias/value closure is needed to make Qwen cite numbers
  reliably -> superseded by the single canonical snapshot/compiler path.
