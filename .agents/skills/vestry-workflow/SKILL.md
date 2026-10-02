---
name: vestry-workflow
description: Vestry repository engineering and closeout contracts. Use for implementation, diagnosis, review, UI, runtime, financial tools, providers, or authorized Git/Linear/release work in Vestry. Not for unrelated tasks merely run from this directory.
---

# Vestry workflow

Deliver the requested outcome through the canonical owner, preserve existing
work, and verify behavior at the boundary that changed. Choose the execution
path appropriate to the task; these are constraints, not mandatory ceremonies.

## Authority and autonomy

Follow system/developer instructions and applicable `AGENTS.md`. The user's
instructions override this skill's guidance. Authorization already granted in
the session remains valid for that scope until changed or revoked; do not ask
again merely because a new turn started.

Within repository guidance, use the named contract in
[CONTEXT.md](../../../CONTEXT.md), then the relevant domain module. Use
[session-precedence.md](session-precedence.md) to investigate historical
disagreements only; its dates do not override current contracts or session
instructions. Source and tests establish actual behavior, not permission to
retain a rejected contract. Resolve a real conflict before changing that behavior.

Treat requests to fix, optimize, or implement as authorization to complete
necessary local work and proportional validation. Resolve routine choices from
context. Ask only when missing information materially changes the outcome or
the next action lacks required authority; continue independent authorized work.
Prepare a concrete, reviewable result before requesting final approval.

Repository-specific action boundaries:

- Preserve pre-existing or unclassified dirty hunks. Inspect the relevant diff
  before editing; do not revert, regenerate over, or delete unrelated work.
  If overlap cannot be resolved without losing it, ask about that exact overlap.
- Build, packaging, signing, and release commands require explicit authorization
  for that operation. Inspect wrappers for transitive build steps; do not use
  watch triggers or replacement processes to bypass this boundary.
- Browser/desktop automation requires explicit authorization for that tool use.
  A screenshot alone grants none. Existing session authorization counts.
- Stage, commit, push, PR, merge, publication, and Linear mutations require the
  corresponding user request. Necessary steps within that request are included
  (for example staging the requested commit slice). A request to classify a
  diff, link Linear issues, and commit includes assigning the represented
  issues to the requesting user, filling missing Fibonacci estimates, and moving
  completed slices to `Ready to deploy`,
  followed by canonical read-back. This is required commit closeout; do not ask
  again or leave completed slices unassigned in `New`/`Todo`. Follow an explicit
  different owner or state. Publication and Project/Initiative updates remain
  separate actions.
  Read [release-handoff.md](release-handoff.md) when that surface is involved.
- Every new Linear issue must satisfy the complete creation contract in
  [release-handoff.md](release-handoff.md#required-creation-fields): correct
  team/project, Chinese title and full scope, applicable labels, assignee,
  non-null Fibonacci estimate, and an explicit evidence-based state. Prepare
  these together before creation and verify them by canonical read-back; never
  defer missing fields until the user notices. Explicit user overrides prevail.
- If a skill rule blocks requested work, link this file and the applicable
  companion, quote the exact rule, and explain the missing authority. Do not
  invent approval gates from implementation advice.

## Working contract

For substantial work, establish the outcome, owning boundary, acceptance
evidence, and authorized side effects. Keep this internal unless explaining a
decision helps the user. Inspect Git status and the relevant diff before
mutation; inspect branch/HEAD when history or closeout matters.

Fix the earliest demonstrated divergence. A complete upgrade includes all
in-scope consumers, persistence/replay where relevant, and removal of superseded
task-owned paths. Preserve intentional external compatibility with an explicit
owner and removal condition. Scope follows the user journey and contract, not
an arbitrary file-count threshold.

Read actual interfaces before depending on them. Batch independent searches or
reads; keep dependent operations and mutations ordered. Do not repeat unchanged
reads, checks, or polls without new evidence. Use subagents only when the active
host/user instructions authorize delegation and an independent subtask warrants
it; this skill does not require delegation or a particular model/effort setting.

In long tasks, preserve the current objective, corrections, completed work,
pending operations, and next unresolved boundary across compaction. A side
question or correction adjusts the active task without silently abandoning it.

## Read only the relevant contracts

Load companions on demand, starting with headings and applicable sections.
A link is a route, not a requirement to recursively load every file.
Checklists are menus of relevant acceptance cases, not universal test suites.

| Task boundary | Read |
| --- | --- |
| Ambiguous shorthand, iterative feedback, reader-facing copy, complex handoff | [collaboration-contract.md](collaboration-contract.md) |
| Diagnosis, implementation, architecture, complete upgrade | [engineering-method.md](engineering-method.md) |
| Layout, forms, pickers, visual acceptance | [frontend-design.md](frontend-design.md), then its surface module |
| Chat events, WebSocket, actor, permission resume, replay, compaction | [chat-runtime.md](chat-runtime.md) |
| Evidence, citations, quantities, final verification | [citation-provenance.md](citation-provenance.md) and the named CONTEXT contract |
| Read/query/action tool schemas, execution snapshots, proposals | [tool-contracts.md](tool-contracts.md) |
| Ledger, Quant, Budget, financial scope and calculations | [financial-tools.md](financial-tools.md); tool contracts if changing the tool boundary |
| Chat rendering, Working rows, Evidence L1/L2, motion | [chat-experience.md](chat-experience.md); frontend modules for affected primitives |
| TTFT, caching, loading stalls, external enrichment | [performance-resilience.md](performance-resilience.md) |
| Provider protocol, continuation, model routing, credentials | [provider-adapters.md](provider-adapters.md), relevant provider only |
| Standup, Git, Linear, PR, estimates, release attribution | [release-handoff.md](release-handoff.md) |
| Desktop shipment or recovery | [vestry-desktop-release](../vestry-desktop-release/SKILL.md) |

## Runtime and validation

For local Vestry UI/API/data failures, default to the user's `just vestry`
runtime: Electron, Vite, Python sidecar, embedded PostgreSQL. Confirm the actual
process, actor, ledger, and data source. Docker/manual uvicorn is a different
runtime; use it when the user identifies that environment. Launch/log details
are in [engineering-method.md](engineering-method.md#local-runtime-evidence).

Choose the smallest check capable of exposing a failure in the changed
contract. Copy/docs/presentational changes usually need diff or link checks;
logic, state, API, and persistence changes need relevant behavior coverage.
After checks pass, expand or repeat only for new changes, failures, or unresolved
risks. Inspect scripts before execution to avoid an unauthorized build.

Activate `venv/` before backend commands, for example
`source venv/bin/activate && pytest <target>`; use the underlying targeted runner
if a wrapper invokes a build. Do not generate tests that merely restate markup
or implementation. Source cleanup does not prove generated artifacts are current.

Review the final task-owned diff and run `git diff --check` for file changes.
Unit tests, real provider replay, rendered Electron/iPhone Simulator acceptance,
and released/installed behavior prove different things. State material gaps.

## Communication and closeout

Use the user's language, precise identifiers, and concise natural prose. Lead
with the outcome or finding, then the reason, verification, and material limits.
Use lists or tables when they help; omit empty template sections and command
diaries. For reviews, findings and file references come first. For fixes,
explain the owner/root cause and why the checked seam matches the failure.
Give a next user action only when needed.

Apply corrections to the result and write from the final accepted decisions.
Keep editing instructions and discarded alternatives out of reader-facing copy
unless they help the reader act or understand a material limit. Use the
[final-reader check](collaboration-contract.md#write-for-the-final-reader)
for replies, documents, and UI copy.

Maintenance rationale and evaluation cases live in [audit.md](audit.md).
They are not required reading during ordinary repository work.
