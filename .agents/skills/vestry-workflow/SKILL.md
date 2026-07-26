---
name: vestry-workflow
description: Enforces Vestry-specific work boundaries, frontend design language, validation, closeout, commit hygiene, and Linear release handoff. Use when working in the Vestry repo, especially for frontend settings, category tables, forms, filters, UI polish, bug fixes, chat/WebSocket/runtime changes, generated API updates, preparing commits, creating PRs, merging release-tracked work, reviewing dirty work, or wrapping up a session.
---

# Vestry Workflow

Use this skill to keep Vestry work reviewable and recoverable. It complements implementation skills such as `diagnose`, `tdd`, `frontend-design`, and `shadcn`; use those for the work itself, then use this for boundaries and closeout.

## Companion Modules

- **Frontend design**: For any Vestry frontend layout, settings, form, table,
  filter, hover/focus, selection, card-network mark normalization, model/effort
  picker, AI usage, Automations chrome, or visual-polish task, read
  [frontend-design.md](frontend-design.md)
  completely before editing UI. Treat it as the current Vestry design baseline;
  the user's latest explicit instruction always overrides an older recorded
  decision. When making persistent design decisions mid-session (padding
  ownership, catalog splits, cascade UX), update that module before closeout.
- **Engineering method**: For diagnosis, architecture work, implementation,
  review, or a bug that crosses layers, read
  [engineering-method.md](engineering-method.md). It defines source-of-truth
  investigation, hypothesis tracing, reference-code use, real-runtime replay,
  proportional testing, and the ban on symptom-by-symptom patching.
- **Chat runtime**: For Chat, WebSocket, session actor, Vestry/model-tool loops,
  streaming, compaction, checkpoints, permissions, progress events, or
  long-running user intents, read [chat-runtime.md](chat-runtime.md).
- **Citation and provenance**: For evidence, facts, formulas, attribution,
  Guardian, confidence, source snapshots, model projections, or final-answer
  verification, read [citation-provenance.md](citation-provenance.md).
- **Professional tool contracts**: For any new or changed read/query/search/
  projection tool, its typed result, query scope, source identity, availability,
  evidence adapter, snapshot verification, or L1/L2 presentation, read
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
  sampling profiles, TLS, model-picker integration, or provider live probes,
  read [provider-adapters.md](provider-adapters.md). It records the complete
  provider-parity contract plus the Qwen3.6 and DeepSeek V4 production
  baselines established on July 25, 2026.
- **Session precedence**: When two remembered decisions appear to conflict,
  read [session-precedence.md](session-precedence.md). It records the normalized
  July 21-22, 2026 decision order and explicitly marks superseded conclusions.

## Authority And Conflict Resolution

Apply guidance in this order:

1. The user's latest explicit instruction in the current turn.
2. A later dated decision in [session-precedence.md](session-precedence.md).
3. The domain companion module for the touched layer.
4. The general rules in this entry file.
5. Legacy implementation behavior or older tests.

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

## Dirty Diff To Linear

When the user asks to organize an existing diff, commit work, or prepare release-tracked work, map the dirty tree to Linear before staging:

- Group changed files into reviewable slices that match the commit boundaries below.
- Search Linear for an active, exact issue for each slice. A completed issue can be cited as context, but do not attach new work to it unless the user explicitly says the work is a continuation of that completed issue.
- If no active exact issue exists, create a new Chinese issue in the Vestry team and Product project before committing.
- Record the issue key next to each slice in the working summary, then include the relevant `VES-xxx` in that slice's commit subject and body.
- If one dirty tree contains multiple unrelated slices, create or reuse a separate Linear issue for each slice. Do not create one broad "catch-all" issue just because the user says "全部 git diff" or asks to commit everything.
- Prefer separate commits per issue. If the user explicitly wants one combined commit after the slice mapping is clear, keep the Linear issues separate and include every relevant `VES-xxx` key in the combined commit subject and body.
- When marking a round as `Ready to deploy`, update every Linear issue represented by the committed diff, not just the first or broadest issue.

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

The current Chat surface uses the WebSocket/session-actor path. The old Chat SSE
routes are removed. For fact hovercards, citations, tool results, and source
metadata, trace `TurnCoordinator` normalization, `chat_run_events` persistence,
active-chain replay, the WebSocket runtime projector, history hydration, and the
chat reducer before changing the renderer.

If a field exists in the tool result but is missing in the UI, check both the
tool fact extractor and the active transport's fact normalization layer before
changing the renderer.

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

End substantial work with this shape:

```markdown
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

Restart needed:
- ...
```

For bug fixes, include:
- Root cause
- Regression test
- Why the test seam matches the user-visible failure
- Any pre-existing failures or blocked validation

For reviews, lead with findings and file references before summary.

## Commit Prep

Do not commit unless explicitly asked. When asked to commit only this round:
- Stage only paths for the current slice.
- Keep generated API changes separate unless the user asks for one combined commit.
- Preserve unrelated dirty files.
- If the user asks to commit all dirty tracked changes, still map and split the diff into Linear slices first. One physical commit may contain multiple slices only after each slice has its own issue and all issue keys are present in the commit message.
- Use Conventional Commits subject plus a blank line and `-` bullet body.
- Never leave a `Co-authored-by:` trailer in the message (see No Author Trailer below).

If a fix follows from a recent regression, include:

```text
- Regression from: <commit hash or feature name>
```

### No Author Trailer

Commit messages must NOT contain a `Co-authored-by:` trailer (e.g. `Co-authored-by: Cursor <cursoragent@cursor.com>`). The agent commit pipeline auto-injects this trailer into `git commit`, and it survives `-m`, `-F`, and `--cleanup=verbatim`. There is no local hook or template to disable.

To produce a clean commit, bypass the porcelain `git commit` and write the commit object directly with the plumbing command `git commit-tree`, which is not intercepted:

```bash
# Stage only the paths for this slice, then:
TREE=$(git write-tree)
PARENT=$(git rev-parse HEAD)
NEW=$(git commit-tree "$TREE" -p "$PARENT" -F /tmp/commit_msg.txt)
git update-ref HEAD "$NEW"
git reset -q   # clear the index; working tree is unchanged
```

For a multi-commit slice, repeat with the previous `NEW` as the next `PARENT`. To rewrite an already-created commit (one that picked up the trailer), reuse its tree:

```bash
TREE=$(git rev-parse HEAD^{tree})
PARENT=$(git rev-parse HEAD~1)
NEW=$(git commit-tree "$TREE" -p "$PARENT" -F /tmp/commit_msg.txt)
git update-ref HEAD "$NEW"
```

Always verify before finishing: `git log -1 --format='%B' | grep -i co-authored` must print nothing.

## Linear Release Flow

Use this when the user asks to commit, push, create a PR, merge, or prepare release-tracked work. Vestry uses `.github/workflows/linear-release.yml`: pushes to `main` create a patch Linear release and tag the merge commit as `vX.Y.Z`; manual runs may choose patch, minor, or major.

Release attribution depends on Linear seeing the issue key. Keep the relevant key, such as `VES-149`, in all stable surfaces:
- Branch name: `codex/ves-149-short-scope`
- Commit subject: `fix(scope): imperative summary (VES-149)`
- PR title: same issue key in the title
- PR body: plain Markdown text such as VES-149, without inline-code formatting
- Merge commit title: preserve the PR title when possible

Linear issue keys in PR bodies must remain ordinary Markdown text. Never wrap
them in backticks or fenced code blocks: inline-code formatting can prevent the
GitHub/Linear integration from recognizing the issue relationship.

For a release PR containing many issues, enumerate every actual key in the
`Linear / 发布` section. When the release PR is intended to complete the
represented issues, follow the established release style and prefix every key
with `Fixes`; use an unprefixed key only for attribution that must not close the
issue. Compact grouped bullets are preferred; keys do not need hyperlinks or
one bullet per issue. Do not rely on a range such as `VES-363–VES-400` to
represent intermediate issues, because integrations may recognize only the two
endpoints. The PR title may use a compact range, but the body must still contain
each key explicitly as ordinary Markdown:

```markdown
## Linear / 发布

本发布包明确修复并交付以下 Linear issue：

* Fixes VES-108
* Fixes VES-359
* Fixes VES-363 · Fixes VES-364 · Fixes VES-365 · Fixes VES-366
* Fixes VES-367 · Fixes VES-368 · Fixes VES-369
```

Before publishing or editing the PR, compare the unique `VES-xxx` keys in the
commit range with the unique plain-text keys in the PR body. The sets must match
unless a key is intentionally context-only and that exception is documented.

If a single commit intentionally contains multiple reviewable slices, include all issue keys in the subject and body, for example `(VES-246, VES-247, VES-248)`, and ensure each issue has its own title, scope label, status, and release-readable description. Do not rely on one umbrella issue to represent unrelated backend, frontend, generated, or copy changes.

If the issue is newly discovered during implementation, create or update the Linear issue before committing. Use the Product project and Vestry team unless the user says otherwise. Labels should reflect the work type, for example `Bug`, `Improvement`, `Feature`, and `PickleLoumal/Vestry`. If the user says the issue should be a sub-issue, respect that relationship; otherwise create it as an independent issue.

Linear issue titles and descriptions should be written in Chinese by default, unless the user explicitly requests another language. Keep stable technical identifiers such as issue keys, branch names, file paths, commands, API field names, and commit/PR release references in their original form.

### Linear Scope Labels

Every issue in the Product project must have a scope label. Valid Vestry scope labels are:
- `frontend`
- `backend`
- `infra`
- `full-stack`

When creating or updating Product issues, add the most accurate scope label before closeout. If a Product issue has no scope label, assign one during Linear hygiene even if no code is being changed. Use one primary scope unless the issue is genuinely cross-layer, in which case use `full-stack`.

Linear label updates replace the issue's label set. When adding a scope label, resend the existing non-scope labels too, including repo labels such as `PickleLoumal/Vestry`, type labels such as `Bug`, `Improvement`, or `Feature`, and agent labels such as `quant`, `orchestrator`, `guardian`, `strategist`, or `scout`. Do not drop those labels while adding scope.

### Commit Shape

Use the user's preferred message style:

```text
fix(subscriptions): derive calendar status from ledger history (VES-149)

- Expose paid subscription occurrence dates from the repository response so calendar status is owned by ledger facts instead of UI date guesses.

- Match paid occurrences from subscription external refs, historical transactions, matching service descriptions, amounts, currencies, accounts, and subscription charge journal entries.

- Regenerate frontend and package CLI API contracts, and add backend plus Vitest coverage for the status contract.

- References #77.
```

Keep bullets as readable prose. Include GitHub issue references such as `Closes #77` or `References #77` when relevant, but do not rely on GitHub issue numbers for Linear release attribution; the `VES-xxx` key is required.

### PR Flow

After validation passes:

```bash
git status --short --branch
git switch -c codex/ves-149-short-scope
git push -u origin codex/ves-149-short-scope
gh pr create --base main --head codex/ves-149-short-scope
```

### Release PR Source And Writing Contract

For a release PR, the commit range is the writing source of truth. Before
drafting or revising the body:

1. Resolve the exact base and head, then read **every complete commit message**
   in the range in chronological order: subject and body, not subjects alone.
2. Build a domain inventory from what those messages explicitly claim. Do not
   summarize from memory, filenames, issue-number ranges, a previous session
   recap, or a generic release template.
3. Read the most recent comparable merged release PR and preserve its stable
   section rhythm and Linear closing syntax where they still fit the current
   release. Use it as a writing reference, never as evidence for features that
   are absent from the current commits.
4. Treat repeated commits as a delivered chain, not disconnected changelog
   fragments. Explain how provider adaptation, runtime ownership, tool
   execution, evidence, persistence, frontend projection, desktop delivery, or
   another represented chain works end to end.
5. Cross-check the final body against the complete commit inventory. Every
   material domain represented by the commits must appear either in the
   overview or an appropriately prominent section.

The `概要` is a comprehensive release narrative, not a short teaser. A reader
who does not expand the remaining sections should still understand:

- the main product and architecture changes;
- the end-to-end user journey they enable;
- the important runtime/provider/tool/evidence or data-contract changes;
- the major frontend, desktop, privacy, observability, release, and
  documentation surfaces actually present in the commit range.

Do not force a domain into the overview when the commits do not contain it.
Conversely, do not bury a major delivered surface in a generic bullet. A
first-class provider adaptation, runtime replacement, accounting boundary,
desktop distribution path, or standalone documentation product deserves its
own named section when the commit messages show substantial work there.

Use this release-body shape unless the current range clearly needs a narrower
one:

```markdown
## 概要
## 功能
### <product or architecture domain>
## <standalone major surface, when warranted>
## 修复
## 契约、迁移与发布
## Linear / 发布
## 验证
## Review 说明
```

Writing quality rules:

- Describe shipped behavior and ownership boundaries precisely. Prefer named
  components, providers, contracts, and user journeys over vague claims such
  as “improved the chain” or “enhanced stability.”
- Group commits by the product capability they collectively deliver; do not
  reproduce 100+ commit messages as a flat changelog.
- Separate new functionality from fixes, contracts/migrations, and release
  operations so reviewers can scan risk by domain.
- Give a standalone docs product the same prominence as application code when
  the commits establish its shell, navigation, search, information
  architecture, deployment, and task-oriented guides.
- Do not add implementation claims merely because a companion module,
  remembered decision, or adjacent diff mentions them. The selected commit
  messages must support every release claim.
- Do not claim a validation command passed unless its actual result is known.
  State aggregate checks that were not run in `Review 说明`.

PR body should contain:
- An `概要` that summarizes the delivered product functionality and user
  journey, not the Git packaging operation. For a broad release, explain how
  the features work together end to end and what users can now accomplish.
- Feature and bug-fix sections grouped by product domain, with contract or
  deployment details kept in their own sections.
- A `Linear / 发布` section containing every issue key as ordinary Markdown
  text, using compact grouped bullets when the release spans many issues.
- GitHub references when relevant.
- Exact validation commands that passed.

Do not use the PR overview to lead with commit count, changed-file count,
insertions/deletions, `main` versus `origin/main`, branch mechanics, or the fact
that the PR packages unpublished commits. Those facts describe the delivery
artifact rather than the release. Put useful scope statistics in `验证` or
`Review 说明`, and keep Draft/readiness rationale in `Review 说明`.

When editing an existing PR body, never pipe generated content directly into
`gh pr edit --body-file -`. A failed middle command, missing `python`, or a
heredoc that consumes stdin can turn the body into an empty string and erase
the PR description. Use a checked temporary file instead:

```bash
gh pr view <number> --json body -q .body > /tmp/pr-body.md
# edit /tmp/pr-body.md with a deterministic script or manual patch
test -s /tmp/pr-body.md
gh pr edit <number> --body-file /tmp/pr-body.md
```

Before running `gh pr edit --body-file`, inspect or validate the temp file is
non-empty and contains the expected section headings. If a script edits the PR
body, use an interpreter that exists in the repo environment such as
`venv/bin/python` or `python3`, and abort before `gh pr edit` if any command in
the preparation pipeline fails.

If the branch already exists or was pushed earlier, do not create duplicates. Reuse the current branch and update the existing PR.

### Merge And Sync

Before merging, inspect the PR:

```bash
gh pr view <number> --json state,mergeable,reviewDecision,statusCheckRollup,baseRefName,headRefName,url,title
```

If the PR is already merged, do not merge again. Sync local main:

```bash
git fetch origin
git switch main
git pull --ff-only
git status --short --branch
git log -3 --pretty=format:'%h %s'
```

If merging manually, prefer the repository's configured merge strategy. After merge, confirm:
- `origin/main` advanced.
- A Linear release workflow/tag appeared when expected.
- Local `main` is clean and aligned with `origin/main`.
