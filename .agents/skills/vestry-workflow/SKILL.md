---
name: vestry-workflow
description: Enforces Vestry-specific authority, work boundaries, architecture routing, frontend design language, validation, and release-safe closeout. Use when working in the Vestry repo, especially for frontend or financial surfaces, tools and proposals, Chat/WebSocket/runtime changes, model routing, generated API updates, dirty-work review, commits, PRs, desktop releases, or session closeout.
---

# Vestry Workflow

Use this skill to keep Vestry work reviewable and recoverable. It complements implementation skills such as `diagnose`, `tdd`, `frontend-design`, and `shadcn`; use those for the work itself, then use this for boundaries and closeout.

## Companion Modules

- **Recurring collaboration contract**: Read
  [collaboration-contract.md](collaboration-contract.md) for every Vestry task.
  It owns prompt interpretation, bounded outcome framing, autonomy inside the
  authorized scope, evidence hierarchy, iterative-feedback consolidation,
  outcome-first communication, validation truth, and closeout order. Domain
  modules below add stricter rules rather than replacing it.
- **Repository domain contracts**: Read the relevant section of
  [CONTEXT.md](../../../CONTEXT.md) when work touches a named cross-layer
  contract such as Overview period series, global search, attributed tool runs,
  tool execution snapshots, evidence references, deterministic quantity
  binding, payment obligations, or Dream evaluation. It records accepted
  repository-wide ownership boundaries; implementation convenience does not
  override it.
- **Frontend design**: For any Vestry frontend layout, settings, form, table,
  filter, hover/focus, selection, card-network mark normalization, model/effort
  picker, AI usage, Automations chrome, or visual-polish task, read
  the contents plus the sections relevant to the touched surface in
  [frontend-design.md](frontend-design.md), then use its validation checklist.
  Treat it as the current Vestry design baseline; the user's latest explicit
  instruction always overrides an older recorded decision. When making a
  persistent design decision mid-session, update that module before closeout.
- **Engineering method**: For diagnosis, architecture work, implementation,
  review, a complete-upgrade request, or a bug that crosses layers, read
  [engineering-method.md](engineering-method.md). It defines source-of-truth
  investigation, hypothesis tracing, reference-code use, complete consolidation,
  real-runtime replay, proportional testing, and the ban on symptom-by-symptom
  patching.
- **Chat runtime**: For Chat, WebSocket, session actor, Vestry/model-tool loops,
  streaming, compaction, checkpoints, permissions, replay, read cursors,
  progress events, or long-running user intents, read
  [chat-runtime.md](chat-runtime.md).
- **Citation and provenance**: For evidence, facts, formulas, attribution,
  Guardian, confidence, source snapshots, model projections, or final-answer
  verification, read [citation-provenance.md](citation-provenance.md).
- **Professional tool contracts**: For any new or changed read/query/search/
  projection or approval-gated action tool, its typed result, query scope,
  source identity, availability, proposal snapshot, evidence adapter, snapshot
  verification, or L1/L2 presentation, read
  [tool-contracts.md](tool-contracts.md). This is the cross-domain baseline;
  domain modules add stricter rules rather than replacing it.
- **Financial tool contracts**: For Quant, Ledger, Budget, cash-flow, account,
  forecast, local financial data, or any tool that emits financial quantities,
  read [financial-tools.md](financial-tools.md) after
  [tool-contracts.md](tool-contracts.md).
- **Chat presentation**: For Chat answer/draft rendering, Working timelines,
  tool rows, citation underlines, Evidence L1/L2, hovercards, or verification
  animation, read [chat-experience.md](chat-experience.md) in addition to
  [frontend-design.md](frontend-design.md).
- **Performance and resilience**: For startup latency, TTFT, provider
  benchmarking, prompt caching, background enrichment, network timeouts,
  loading stalls, or duplicated requests, read
  [performance-resilience.md](performance-resilience.md).
- **Model provider adapters**: For adding or changing an LLM provider,
  OpenAI-compatible local/private deployments, Chat Completions bridges,
  reasoning fields, native or recovered tool calls, provider continuation,
  sampling profiles, model preference/default resolution, TLS, model-picker
  integration, or provider live probes,
  read [provider-adapters.md](provider-adapters.md). It records the complete
  provider-parity contract plus the Qwen3.6 and DeepSeek V4 production
  baselines established on July 25, 2026.
- **Session precedence**: When two remembered decisions appear to conflict,
  read [session-precedence.md](session-precedence.md). It records the normalized
  July 21-22, 2026 decision order and explicitly marks superseded conclusions.
- **Git, Linear, PR, and status-update handoff**: Before estimating or mutating
  Linear issues, staging, committing, pushing, opening or editing a PR, writing
  a Project/Initiative status update, merging, or checking release attribution,
  read [release-handoff.md](release-handoff.md). It owns commit shape, Linear
  issue mapping and estimates, release-PR/status-update writing, and post-merge
  sync.
- **Desktop shipment**: For packaging, signing, notarization, publication,
  rollout, recovery, or release verification, load the separate
  [vestry-desktop-release skill](../vestry-desktop-release/SKILL.md) after this
  skill. Do not infer the desktop state machine from generic Git closeout.

## Authority And Conflict Resolution

Apply guidance in this order:

1. The user's latest explicit instruction in the current turn.
2. A later dated decision in [session-precedence.md](session-precedence.md).
3. A named repository-wide contract in [CONTEXT.md](../../../CONTEXT.md).
4. The domain companion module for the touched layer.
5. The general rules in this entry file.
6. Legacy implementation behavior or older tests.

Passing tests do not make an older contract authoritative. When a newer user
decision intentionally changes a behavior, update the implementation, the
targeted tests, and the relevant companion module together. Do not preserve a
known-bad compatibility field, UI branch, or validator rule merely because an
old test asserts it.

## Start Of Work

Before changing files, establish the work surface:

```bash
git status --short
git branch --show-current
git log -1 --oneline
```

Classify existing dirty files as:
- Current task
- Pre-existing user/agent work
- Generated artifacts
- Local-only noise

Do not mix unrelated dirty files into the current task. If the task maps to Linear, name the issue in the working summary.

For substantial work, also establish the compact working brief from
[collaboration-contract.md](collaboration-contract.md): outcome, boundary,
acceptance, authorized mutations, and non-goals. Once those are clear, continue
through the full safe in-scope workflow without asking the user to reconfirm
ordinary inspection, implementation, review, or proportional validation steps.
Do not let that autonomy expand into Git, Linear, PR, browser/desktop control,
build, release, publication, or destructive actions that were not separately
authorized.

## Local Runtime Default — Hard Rule

When the user reports a Vestry UI, browser-console, API, startup, or local-data
problem, assume their active local runtime was launched with `just vestry`
unless they explicitly say they are using the Docker/web-development stack or a
standalone backend. The `just vestry` path is Electron + Vite + the Python
desktop sidecar + embedded PostgreSQL; it is not the `docker compose` + manual
`uvicorn` startup path documented for server/web development.

Build the diagnostic feedback loop against that real desktop runtime:

1. Read `Justfile` and `desktop/scripts/dev.sh` when the launch chain matters.
2. Inspect the Electron sidecar log first. In development its normal location
   is `~/Library/Logs/@vestry/desktop/vestry-backend.log`; if the Electron app
   name or packaging mode differs, resolve the exact log path from
   `desktop/src/main.ts` / Electron's `app.getPath("logs")` rather than guessing.
3. Trace failures through the sidecar's embedded database and desktop data home
   (`~/Library/Application Support/Vestry-Dev` in development) before checking
   Docker services or server-mode DSNs.
4. Correlate the user's failing request path and timestamp with the sidecar
   traceback. Browser console status codes alone are symptoms, not root-cause
   evidence.
5. Do not start a separate `uvicorn`, Docker database, or replacement backend
   and treat its behavior as reproduction of a `just vestry` failure. A
   standalone process is allowed only as a clearly labeled isolated probe after
   the desktop-runtime evidence has been captured; stop it afterward and do not
   let it contend for the sidecar port.

For `just vestry`, an unauthenticated `GET /admin/auth/me` probe may legitimately
return `401` because the admin SPA uses a separate cookie session. Do not group
that expected auth probe with user API `500` responses without traceback
evidence that they share a cause.

## Preserve Existing Work — Hard Rule

Treat every pre-existing or unclassified dirty hunk as user-owned work. During
implementation, **never roll it back, restore it to `HEAD`, delete it, or rewrite
it merely because it appears unrelated, surprising, visually inconsistent, or
outside the current task**.

This prohibition applies to every mechanism with rollback-equivalent effects,
including:

- `git restore`, `git checkout`, `git reset`, or destructive clean commands.
- Reverse patches, applying the inverse of `git diff`, or replacing a file with
  its `HEAD` contents.
- Reformatting, regeneration, codemods, or whole-file rewrites that erase dirty
  hunks outside the current task.
- “Cleanup” edits that remove another person's CSS, layout, copy, tests, debug
  work, or partially completed implementation.

Do not infer ownership from visual style, task relevance, timestamps, which
agent last touched the file, or whether a change looks accidental. If this
session did not create a hunk and cannot prove that it owns the hunk, preserve
it.

When current work overlaps an existing dirty file:

1. Inspect the actual diff and isolate the smallest task-owned hunk.
2. Edit around pre-existing hunks whenever technically possible.
3. If the change cannot be made safely without overwriting or reverting an
   existing hunk, stop and ask the user for direction before writing.
4. Only revert existing work when the user explicitly authorizes that exact
   revert for the current turn. A general request to “clean up”, “finish”, or
   “remove unrelated changes” is not sufficient authorization.

If user-owned work is accidentally overwritten, stop implementation
immediately, disclose the exact files and mechanism used, and prioritize
recovery from local history, patches, logs, or backups. Do not continue making
changes or conceal the loss behind a clean diff.

## Tool Permission Boundaries

Do not use Browser Use, the in-app browser, Chrome automation, or Computer Use in this repo unless the user explicitly authorizes that tool use for the current turn. Screenshots, browser comments, and page evidence are context only; they do not grant permission to control the browser or desktop.

When local UI verification would normally use Browser Use or Computer Use but permission has not been granted, use non-interactive validation instead, such as targeted Vitest, TypeScript/Biome checks, `git diff --check`, local source inspection, or terminal logs. State clearly when visual/browser verification was skipped because tool permission was not granted.

## Local Source Of Truth

For user-visible local app data or calculation issues, inspect the local source of truth before theorizing or proposing a fix:
- Prefer the running local API payload, local database rows, or repository/service function output that backs the current screen.
- Do not infer from screenshots or UI copy alone when the backend payload can be read locally.
- If authentication is required, load the local dev token from repo-local env/config without printing secrets.
- After collecting the local data, state the concrete payload fields that explain the observed UI.

## Scope Rules

Keep each slice narrow enough to review. If a change touches more than 25 non-generated files, plan a split before finalizing.

Prefer these commit boundaries:
- Backend contract or migration
- Generated API contracts
- Frontend integration
- UI polish
- Tests or docs-only cleanup

Generated files should usually be isolated in a commit like:

```text
chore(api): refresh generated contracts for <feature>
```

Do not include `.DS_Store`, local DB dumps, local snapshots, or ad hoc debug logs in task commits.

## Complete Upgrade And Consolidation — Hard Rule

When the user asks for a complete fix, full upgrade, complete optimization, or
equivalent wording, do not silently reinterpret it as a quick first version,
partial scaffold, compatibility wrapper, or intentionally incomplete MVP.
Read `Complete upgrade, consolidation, and stability` in
[engineering-method.md](engineering-method.md), define the bounded end-to-end
acceptance path, upgrade the existing canonical owner, migrate every in-scope
consumer, and remove superseded shadow paths. Defensive code must map to a real
trust boundary or observed failure; TDD and validation remain proportional, not
ceremonial.

## Frontend Icon Policy

For new frontend UI icons, use Hugeicons:

```tsx
import { SomeIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
```

Do not introduce new `lucide-react` icon imports. If a touched component already uses lucide icons, migrate the icons touched by the current change to Hugeicons unless the user explicitly asks to preserve a specific existing icon. Existing legacy lucide usage can remain outside the current slice, but do not expand it.

All frontend icons and brand marks must render without redundant outer
containers. This applies to semantic, status, navigation, picker, empty-state,
decorative, and brand icons. Do not wrap an icon in an extra `span`/`div` merely
to add a pale fill, border, radius, fixed tile, or layout convenience. When an
icon is actionable, the real `button` or `a` may own the accessible hit target
and hover/focus state, but the icon must be its direct child; do not insert a
second decorative icon container inside that control. A wrapper is acceptable
only when it owns necessary non-redundant behavior that the icon itself cannot
provide, and it must not create visible tile chrome by default.

**Sharp arrows exception:** directional arrows (chevron left/right/up/down,
left-right, reload, up-right, down-left) must use the sharp-cornered icons in
`frontend/src/components/common/sharpArrowIcons.ts` instead of the rounded
Hugeicons arrow set. Keep the same export names and `HugeiconsIcon` wrapper;
only the SVG geometry changes. Do not reintroduce rounded Hugeicons arrows for
navigation, transfer connectors, mapping canvas arrows, or select chevrons.

## Frontend Title Casing

For frontend UI titles, headings, card titles, tab labels, and section titles,
use sentence case: capitalize only the first word unless a later word is a
proper noun, product name, acronym, or required domain term.

Do not use all-caps title text, title case, or Tailwind/CSS `uppercase` on
titles. Prefer `Activity timeline`, `Installment payments`, and
`Dream profile`; avoid `ACTIVITY TIMELINE`, `Activity Timeline`, and
`Installment Payments`.

Small metadata labels may keep existing uppercase styling only when they are
not acting as a title and the current task does not touch that copy. Do not add
new uppercase styling for title-like UI text.

## Frontend Form Copy and Scrolling

In create/edit forms, do not add helper copy that merely restates a field label,
describes an implementation detail, narrates what the backend derives, or
repeats behavior already evident from the control. Keep helper or status text
only when it communicates a blocking prerequisite, validation error, destructive
consequence, materially ambiguous accounting meaning, or live loading/error
state. Prefer a quiet label-and-control row for self-explanatory switches. Do
not add generic section headings such as `Contract`, `Schedule and fee`, or
`Posting` when the adjacent field labels already provide the hierarchy; match
the Add account form and use compact spacing to group those fields.

Scrollable workspace forms and dialogs must keep wheel, trackpad, touch, and
keyboard scrolling functional while hiding the visual scrollbar by default.
Use the shared `scrollbar-hide` utility on the actual overflow container; do not
disable overflow or clip reachable form content.

## Frontend Inline Underlines

For inline numeric or fact-like values that need a subtle underline affordance, reuse the `FactSpan` underline language:

```tsx
className="inline rounded-sm underline decoration-zinc-300 underline-offset-2 transition-colors hover:decoration-zinc-700 focus-visible:decoration-zinc-900"
```

Keep the underline on the value itself, not the label text. Do not simulate this with `border-b`; it sits too low and diverges from chat/fact styling.

## Landing Product Copy

For landing pages, product marketing copy, and UI polish used as a selling surface, do not present review, approval, confirmation, user choice, read-only behavior, "ready/prepared for you", or "will not write/post without you" as product benefits. Avoid phrases such as `review`, `for your review`, `proposal`, `proposed for your review`, `confirm`, `choose`, `prepared`, `ready`, and equivalent wording when the point is "the user can decide before writing" or "the system is waiting to show the user."

Lead with Vestry's actual capability instead: history matching, professional statistics, ledger mapping, evidence-backed calculation, citation, reconciliation, subscription cadence detection, budget modeling, and traceable outputs. Functional labels may still use the domain terms required by the real workflow or component API, but marketing copy should not sell the holdback/review step.

## Vestry Hot Paths

When touching chat streaming, tool permissions, citations, or artifacts, verify the full chain:

```text
ModelToolLoop / AnswerVerifier -> RunEventEmitter -> durable event store
  -> SessionActor fan-out -> /agents/ws -> runtime projector
  -> reducer -> history hydration -> renderer
```

`AnswerVerifier` is deterministic and remains on the live publication path.
`ShadowEvaluationRunner` is asynchronous measurement only: it must not delay,
rewrite, suppress, or trigger a second pass over the canonical live answer.
Model value references are run-local authoring handles; final publication
resolves them to canonical evidence and never exposes them as user-facing IDs.

The current Chat surface uses the WebSocket/session-actor path. The old Chat SSE
routes are removed. For fact hovercards, citations, tool results, and source
metadata, trace `TurnCoordinator` normalization, `chat_run_events` persistence,
active-chain replay, the WebSocket runtime projector, history hydration, and the
chat reducer before changing the renderer.

If a field exists in the tool result but is missing in the UI, check both the
tool fact extractor and the active transport's fact normalization layer before
changing the renderer.

Approval-gated actions have two distinct gates:

```text
tool permission -> execute proposal tool -> proposal-group approval -> write
```

Chat prose or tool permission is not ledger approval. The tool result must carry
the complete render contract (`answer_part=proposal_ref`, `answer_token`, and
the server-owned `proposal_group`) through persistence, replay, WebSocket
projection, and history hydration. On proposal `409`, merge and retry only when
the response includes a newer `proposal_group`; a detail-only response requires
GET hydration, and failed/not-actionable groups remain non-editable.

When touching structured artifacts or GenUI output, check:
- Tool result returns an explicit answer token or rendering contract.
- Skill output contract does not ask the model to duplicate the same table in Markdown.
- Finalize does not secretly inject duplicate artifact tokens.
- Frontend renderer has coverage for artifact, citation, and Markdown mixed content.

When touching API response schemas, add both:
- Backend response-model validation at the write/read seam.
- Frontend usage or generated-type coverage where the field is rendered.

## Validation

Always run the smallest meaningful checks for the touched layers. Prefer targeted tests over full-suite noise.

## No Autonomous Build — Hard Rule

Do not run builds unless the user explicitly asks for that exact build in the
current turn. The agent must never start a build merely to validate its own
changes, refresh a running app, preview UI, or complete a default closeout.

This prohibition includes direct build commands and wrappers that invoke them,
including:

- `npm run build`, `npm run build:desktop`, `vite build`, and `tsup`.
- Electron `pack`, `dist`, `electron-builder`, release, packaging, signing, and
  notarization commands.
- `just`, Make, CI, test, or shell-script targets that run any build step
  internally.

Before running a validation script, inspect its package/Justfile definition
when there is any chance it wraps a build. If a test script runs a build first,
invoke the underlying targeted test runner directly instead. Type checking,
targeted tests, lint, formatting checks, `git diff --check`, and source
inspection remain allowed when they do not transitively trigger a build.

Do not bypass this rule by touching source files to trigger a watch build,
starting a replacement dev process, or asking another agent/tool to run the
build. If runtime verification requires rebuilt artifacts, report that a user
run/restart is required and provide the exact command without executing it.

Do not over-validate by habit. For narrow UI polish, copy, spacing, Tailwind class, or presentational-only changes, use the lightest relevant validation such as `git diff --check` or no command if the edit is visually obvious and low risk. Run TypeScript, Vitest, pytest, ruff, or Biome only when the change touches types, data flow, shared logic, API contracts, state transitions, or a bug seam where a targeted regression check is useful. Do not repeatedly run the same check after every tiny follow-up unless the follow-up could affect that check.

Baseline finish commands:

```bash
git diff --stat
git diff --check
```

Backend examples:

```bash
source venv/bin/activate && pytest <targeted tests>
source venv/bin/activate && ruff check <touched python files>
```

Frontend examples:

```bash
cd frontend && npm run test -- <targeted test file>
cd frontend && npx biome check <touched frontend files>
```

If repo-wide lint/build is known to fail from existing backlog, say that clearly and use targeted checks.

## Closeout Template

End substantial work with the outcome-first shape from
[collaboration-contract.md](collaboration-contract.md). Lead with the capability,
root cause, decision, or current state; keep file and command narration as
supporting evidence:

```markdown
Outcome:
- ...

Changed:
- Backend:
- Frontend:
- Generated:
- Tests:

Verified:
- ...

Not verified:
- ...

Known unrelated dirty files:
- ...

Next user action / restart needed:
- ...
```

For bug fixes, include:
- Root cause
- Regression test
- Why the test seam matches the user-visible failure
- Any pre-existing failures or blocked validation

For reviews, lead with findings and file references before summary.

## Git And Release Closeout

Do not commit, stage, push, create or edit a PR, merge, publish, or mutate Linear
unless the user explicitly requests that action. When authorized, read
[release-handoff.md](release-handoff.md) before acting. It contains the complete
dirty-diff mapping, commit-message, issue-attribution, PR-writing, and merge-sync
contract.

Treat Linear issues, commits, PRs, releases, and Project/Initiative status
updates as separate mutation surfaces. Authorization to slice and commit a diff
does not authorize a status update; an explicit `no update` instruction is a
hard prohibition on creating or editing Project/Initiative updates.

Desktop packaging, signing, notarization, updater publication, rollout, and
recovery additionally require the separate
[vestry-desktop-release skill](../vestry-desktop-release/SKILL.md). A merged PR
or successful Apple status alone is never evidence that a desktop release is
complete.
