# Vestry Git, Linear, And PR Handoff

Read the relevant section when preparing or executing Git, Linear, PR, merge,
or release-attribution work. Preparation is read-only; mutation needs the
corresponding session authorization. Read the main
`vestry-workflow` skill first. Desktop packaging, signing, notarization,
publication, rollout, and recovery additionally require
`../vestry-desktop-release/SKILL.md`.

## Contents

1. [Authorization and scope](#authorization-and-scope)
2. [Dirty diff to Linear](#dirty-diff-to-linear)
3. [Linear issue contract](#linear-issue-contract)
4. [Commit contract](#commit-contract)
5. [Release attribution](#release-attribution)
6. [PR flow](#pr-flow)
7. [Release PR writing](#release-pr-writing)
8. [Project and initiative status updates](#project-and-initiative-status-updates)
9. [Merge and sync](#merge-and-sync)
10. [Closeout checklist](#closeout-checklist)

## Authorization And Scope

- Do not stage or commit merely because implementation is complete.
- Do not push, create/edit a PR, merge, publish, or mutate Linear unless the
  user explicitly requests that action.
- A request to slice a diff, map it to Linear, and commit authorizes the complete
  issue closeout: create/reuse the exact issues, assign them to the requesting
  user, fill missing Fibonacci estimates, record commits and validation, and
  move completed slices to `Ready to deploy`. These are necessary parts of that request, not separate
  approval gates. Honor an explicit different assignee or state.
- Unrelated issue mutations, Project/Initiative status updates, PRs,
  releases, and pushes remain separately scoped actions. Do not create or edit a
  Project/Initiative status update unless the user separately asks for it.
  `No update` prohibits those narrative updates; it does not suppress required
  issue assignee/estimate/state reconciliation unless the user explicitly says so.
- Preserve every unrelated dirty file and hunk. Stage only the authorized
  slice.
- Inspect branch, HEAD, status, and the complete relevant diff before mutation.
- Reuse an existing branch, PR, or issue when it already represents the exact
  work. Do not create duplicates.
- Include the implementation and validation detail necessary for an authorized
  issue/PR to be reviewable. Omit secrets and unrelated private financial data.
  If necessary sensitive content is outside the authorized payload, prepare
  the concrete text and ask about that content only; do not re-confirm an
  already authorized ordinary issue/PR description.
- After every external write, read the canonical issue, comment, status update,
  PR, or release object back before claiming success. If a call was interrupted
  or its outcome is uncertain, inspect the existing remote state before retrying
  so the retry does not duplicate content.

## Dirty Diff To Linear

Before staging release-tracked work:

1. Resolve the exact working set. When the user says `new diff` without naming
   another range, use staged and unstaged tracked changes against current
   `HEAD`, plus task-related untracked files after classification. Do not pull
   earlier commits that merely make the branch ahead of `origin/main` into the
   round. Expand to an unpublished branch range, PR range, or since-update range
   only when the user explicitly asks for it.
2. Partition that working set into independently reviewable product slices.
3. Search Linear for one active exact issue per slice.
4. Use a completed issue only as context unless the user explicitly says the
   new work continues it.
5. Create or update a missing issue when issue mutation is authorized. Otherwise
   prepare the mapping and report the gap without inventing an external write.
6. Prefer one commit per issue. A combined commit is allowed only after every
   represented slice has its own issue and every key appears in the commit.
7. After committing completed slices, assign every represented issue, fill any
   missing estimate, and move it to `Ready to deploy`. Read each issue back and
   verify its assignee, state, non-null Fibonacci estimate, exact commit hash,
   and validation record. A combined commit must reconcile every issue key it
   represents. Do not leave this for the user to request again.

Do not combine unrelated journeys under an umbrella issue merely because the
user says to commit all changes. Keep generated API changes with their owning
contract when that makes the slice easier to review; separate them when useful
or explicitly requested.

A cohesive user journey may remain one slice even when it includes its focused
regression test or a policy-ordering fix required to make that journey safe.
Split by independently reviewable ownership and release risk, not mechanically
by file count. Always keep local-only noise and unrelated untracked artifacts
outside the working set and report them after commit.

## Linear Issue Contract

Use the Product project and Vestry team unless the user specifies otherwise.
Write issue titles and descriptions in Chinese by default while preserving
stable identifiers, paths, commands, API fields, and issue keys in their
original form.

Use one primary scope label per Product issue:

- `frontend`
- `backend`
- `infra`
- `full-stack` only for genuinely cross-layer work

When updating labels, resend the complete intended label set. Linear label
updates replace rather than append; preserve repo, type, and agent labels such
as `PickleLoumal/Vestry`, `Bug`, `Improvement`, `Feature`, `quant`,
`orchestrator`, `guardian`, `strategist`, and `scout` where applicable.

Respect an explicitly requested parent/sub-issue relationship. Otherwise keep
an independently useful issue independent.

Describe the complete represented feature rather than only the changed files or
internal architecture. A new issue should normally contain background, the
user-visible journey and actions, authoritative state/recovery or failure
behavior, explicit boundaries, acceptance criteria, and intended validation.
For a docs/audit-only slice, state explicitly that it changes no product
behavior instead of implying that the reviewed design is already shipped.

### Required Creation Fields

Creation is incomplete unless all applicable fields below are supplied in the
initial write and verified by canonical read-back. They are a required contract,
not optional checklist examples. Resolve them before calling `save_issue`.

| Field | Required value |
| --- | --- |
| Team and project | Vestry / Product unless explicitly overridden |
| Title and description | Chinese by default; complete represented journey, boundaries, acceptance and validation |
| Labels | One primary Product scope label plus applicable repository, type and domain labels |
| Assignee | Verified requesting user's identity; default Jiajun Jiang (jacky), unless explicitly overridden |
| Estimate | A non-null value from `0, 1, 2, 3, 5, 8, 13, 21`, based on the full scope |
| State | Explicitly selected from actual delivery evidence; completed committed slices awaiting deployment use `Ready to deploy` |

Genuinely unstarted or unfinished work uses its truthful backlog/active state.
Do not let API defaults leave completed work in `New`, and do not use `Triage`
as a substitute for completed delivery or a user-requested deletion. Preserve
explicit user overrides and report any required field that cannot be resolved.
Creating an issue already includes setting these fields; no separate estimate
or assignment authorization is needed.

Before creation, search the team for the exact scope, including issues outside
Product and GitHub-synced issues; compare linked PR/issue identity to avoid
duplicates. Reuse the canonical issue. When deletion is explicitly requested,
delete that exact issue through a supported capability; changing its state is
not deletion. If deletion is unavailable, report it as still pending.

After creation, verify team, project, title/description, labels, assignee,
estimate and state on the canonical issue. Repair omissions within the same
authorized operation. At commit closeout, also record the exact commit hash and
known validation, and recheck every represented issue, including reused issues.

### Assignee And Delivery State

- Resolve the requesting user's Linear identity (`get_user` with `me`) and set
  `assignee` when creating a slice issue. For this workspace the default owner is
  Jiajun Jiang (jacky); verify the account rather than guessing an ID. An explicit
  requested owner takes precedence. Reused issues must also have their intended
  owner reconciled at closeout.
- A completed, committed slice awaiting deployment belongs in `Ready to deploy`,
  even when its commit is still local. Do not equate that state with push, merge,
  deployed behavior, or `Done`; disclose unrun checks and deployment steps in the
  issue. A newly introduced failure or unfinished implementation is a real
  blocker: keep its truthful active state and report the exact exception.
- When correcting "all issues are New/unassigned", inspect the exact represented
  commit range and reconcile every matching issue, including all keys in combined
  commits. Do not move unrelated backlog merely because it is also `New`.
- Read back the canonical issue after each write. Closeout is incomplete until
  every represented completed slice has the correct owner, `Ready to deploy`
  state, non-null Fibonacci estimate, exact commit reference, and known
  validation results. Fix descriptions or local reports that incorrectly say
  the issue remains `New`.

### Estimates

Use Vestry's exact Fibonacci estimate scale and no other values:

```text
0, 1, 2, 3, 5, 8, 13, 21
```

`0` is a real estimate, not the absence of an estimate. Use it only when the
represented scope genuinely requires no implementation effort, with a concrete
reason; never use it as a missing-value filler or merely because work is Done.
New issues must include an estimate unless the user explicitly requests that
they remain unestimated. Before assigning or correcting estimates, inspect this
workflow first, then read the complete issue
and the represented diff/spec. Judge end-to-end implementation, migration and
compatibility risk, cross-layer coordination, and proportional validation; do
not estimate from file count, title length, or a generic 1-5 scale.

Estimate the complete represented work, including proportional validation,
even for historical Done issues; do not substitute remaining effort. Preserve
existing estimates unless the user explicitly requests re-estimation.

For a bulk estimation request, apply the user's exact project, archive and date
scope, paginate the entire matching set, and inspect each missing issue before
assigning an allowed value. A Product-only request must not touch other projects
or issues without a project. Do not impose a recent window unless requested or
bulk-fill the same value because issues were created together. Read back every
write and re-query the full scope to confirm no unestimated issue remains;
report exact counts and any exceptions.

## Commit Contract

Use Conventional Commits with an imperative subject, plain-text Linear issue
keys, one blank line, and readable `-` bullet paragraphs:

```text
fix(subscriptions): derive calendar status from ledger history (VES-149)

- Expose paid occurrence dates from ledger facts instead of UI date guesses.

- Preserve source identity across API projection and generated clients.

- Add focused backend and frontend regressions.
```

- Include every represented key in a combined commit subject and body.
- Include `Regression from: <commit or feature>` when a fix follows a recent
  regression.
- Include GitHub `Closes #...` or `References #...` when relevant, but never
  use GitHub issue numbers as a substitute for `VES-xxx` attribution.
- Never add a `Co-authored-by:` trailer.
- Commit bodies must contain real blank lines between `-` bullet paragraphs.
  Never leave literal `\n` or `\n\n` escape text in Git history. After every
  commit or amend, read the complete message with
  `git log -1 --format='%B'`, verify every represented key, and verify that no
  co-author trailer or escaped newline remains.
- After a successful issue-bearing commit in an authorized Git/Linear closeout,
  record the exact commit hash and known validation results, reconcile the
  assignee and missing estimate, and move the completed slice to `Ready to deploy`.
  Verify all fields by canonical read-back before claiming the slice complete.
  No extra status, estimate or assignment request is needed. Follow the Assignee And Delivery State contract
  for explicit overrides and genuinely unfinished work.

Use the normal repository commit path and its hooks. If tooling changes the
prepared message, inspect that configuration and correct it within authorization;
do not bypass hooks with commit-tree/update-ref or reset unrelated staged work.

## Release Attribution

Keep each Linear key in every stable release surface:

- branch: `codex/ves-149-short-scope`
- commit subject: `fix(scope): imperative summary (VES-149)`
- PR title: include the same key
- PR body: ordinary Markdown text, never inline/fenced code
- squash/merge subject: preserve the issue-bearing PR title

For multi-issue PRs, enumerate every exact key in `Linear / 发布`; never use a
range as a substitute for intermediate keys. Use `Fixes VES-xxx` when the PR is
intended to complete the issue and an unprefixed key only for context that must
remain open.

Before publishing or editing the PR, compare unique issue keys in commit
subjects across the exact release range with unique plain-text keys in the PR
body. The sets must match unless a context-only exception is documented.

The guarded Linear release sync extracts issue keys from commit subjects and
fails closed when either dry-run or completed output contains an absent or
empty `issues` array. A release range with no issue-bearing commit subject is
invalid; do not bypass the guard with body-only attribution.

## PR Flow

After proportional validation passes:

```bash
git status --short --branch
git switch -c codex/ves-149-short-scope
git push -u origin codex/ves-149-short-scope
gh pr create --base main --head codex/ves-149-short-scope
```

Use the repository's existing branch and PR when present. Inspect rather than
recreating:

```bash
gh pr view <number> --json state,mergeable,reviewDecision,statusCheckRollup,baseRefName,headRefName,url,title
```

## Release PR Writing

The exact commit range is the source of truth:

1. Resolve base and head.
2. Read every complete commit message in chronological order, including body.
3. Build a domain inventory only from those commits.
4. Read the most recent comparable merged release PR for stable section rhythm,
   never as evidence for absent functionality.
5. Explain represented end-to-end chains rather than flattening commits into a
   changelog.
6. Cross-check every material domain and exact issue key before publishing.

Use this shape unless the current range is materially narrower:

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

The `概要` must explain shipped capability, ownership boundaries, and the user
journey. Do not lead with commit counts, file counts, branch mechanics, or the
fact that the PR packages unpublished commits. Put useful scope statistics and
readiness caveats in `验证` or `Review 说明`.

Apply the same outcome-first discipline to the user-facing handoff: start with
what users can now accomplish and the current release state. Commands, files,
commit mechanics, and validation counts are supporting evidence rather than the
story itself.

`功能` is a feature-level account, not an architecture inventory. For every
material product domain, describe the complete user journey: entry point,
available actions, server-owned state or authority, approval/recovery/error
behavior, final result, and downstream surfaces that consume it. State what a
user can now accomplish and how the behavior remains correct across refresh,
reconnect, retries, concurrency, or partial failure when those conditions are
represented. Internal aggregates, migrations, generated clients, schemas, and
refactors support that account but cannot substitute for it; place them under
`契约、迁移与发布` unless they directly change the user journey.

- Name providers, contracts, components, and journeys precisely.
- Group commits by delivered capability.
- Separate functionality, fixes, contracts/migrations, and release operations.
- Give a standalone documentation product first-class treatment when the
  commits establish one.
- Do not claim a command passed unless its result is known.
- Include exact validation commands that passed and disclose aggregate checks
  that were not run.

When editing an existing PR, never pipe generated content directly to
`gh pr edit --body-file -`. Preserve and validate a temporary file first:

```bash
gh pr view <number> --json body -q .body > /tmp/pr-body.md
test -s /tmp/pr-body.md
# edit and verify expected headings
gh pr edit <number> --body-file /tmp/pr-body.md
```

Abort before mutation when body preparation fails or the file is empty.

## Project And Initiative Status Updates

Write or edit a Linear Project/Initiative status update only when explicitly
requested. A commit closeout, issue-estimation pass, PR operation, or generic
`follow the workflow` request does not imply a status update. If the user says
no update, do not create, edit, or replace one.

Use the exact delta since the prior update as the source of truth:

1. Read the previous update and resolve its timestamp or recorded base commit.
2. Read every complete commit message in the delta chronologically.
3. Inventory the represented product domains and exact Linear keys.
4. Read the current Release PR Writing requirements above and the latest
   comparable merged release PR for section rhythm.
5. Separate functionality already released from local, unmerged, or otherwise
   unpublished work.
6. Derive health from concrete delivery and validation evidence; do not make a
   project `onTrack` merely because implementation volume is high.

Use the same section discipline as a release PR: `概要`, `功能`, domain-specific
subsections, `修复`, `契约、迁移与发布`, `Linear / 发布`, `验证`, and
`Review 说明`. The Initiative update may frame strategic impact and ownership;
the Product update should be more exhaustive. Both must still contain complete
feature-level journeys rather than a flattened list of architectures, commits,
files, endpoints, or test counts.

For each major feature, cover what the user can do, the important state changes,
recovery and failure behavior, and the observable result across affected
surfaces. Put commit/file statistics, generated-code volume, local branch state,
and unresolved checks in `验证` or `Review 说明`. Enumerate every exact issue key
in `Linear / 发布`; never use a range as a substitute.

When correcting a materially wrong update, edit the existing update in place
instead of creating a duplicate, preserve or deliberately revise its health
with evidence, and read it back after mutation to verify body, health, type,
and URL.

### Standup Summary Content Boundary

For a daily Standup summary, write Chinese natural-language Markdown grounded
only in the requested time window's verifiable commits, PRs, and represented
issues. Use this section order: `Summary`, `Highlight`, applicable `New`,
`Changed`, `Fixed`, or `Docs` classifications, `Validation`, and `关联 Issue`.
Omit empty classification sections. `Summary` may use prose; every other
section uses Markdown lists. Do not expose classification guidance, commit
hashes, unnecessary filenames, or code blocks in the narrative.

`Summary` is exclusively a content summary: state the delivered capabilities,
observable product behavior, and user journey changes. Do not put readiness
judgments, unresolved failures, test counts, unrun checks, time-window choices,
commit or PR counts, local/remote/push state, or self-assessment in `Summary`.
Do not append a qualification such as "not deployable" or "cannot yet claim"
after the content summary. Put every such evidence boundary under `Validation`.

Apply the same content-first boundary to `Highlight`: select the most important
delivered behaviors without attaching validation caveats. `Validation` owns
the exact Git/PR query scope, test evidence, baseline comparison, unrun checks,
deployment/release state, and any limits on what the evidence proves. List each
related Linear issue explicitly under `关联 Issue`; do not replace the list with
an issue range.

## Merge And Sync

If the PR is already merged, do not merge it again. Otherwise inspect checks,
review state, base/head, and mergeability, then use the repository's configured
merge strategy.

After merge:

```bash
git fetch origin
git switch main
git pull --ff-only
git status --short --branch
git log -3 --pretty=format:'%h %s'
```

Confirm `origin/main` advanced, local `main` matches it, and the expected Linear
release workflow/tag appeared. A generic Linear release tag is not a desktop
shipment; desktop closeout remains owned by `vestry-desktop-release`.

## Closeout Checklist

- [ ] Every changed slice maps to the correct active issue, without a duplicate.
- [ ] Every new issue passed all Required Creation Fields in its initial write
      and canonical read-back, or has an explicit user override.
- [ ] Every represented issue has the intended assignee; newly created issues
      were not left unassigned.
- [ ] Every completed committed slice is `Ready to deploy`, with exact hash and
      validation recorded and all fields read back; any explicit override or
      unfinished slice is reported individually.
- [ ] `New diff` used the working tree against current `HEAD` unless another
      range was explicitly requested.
- [ ] Every new or represented closeout issue has a non-null estimate unless
      explicitly overridden. Every estimate is one of `0, 1, 2, 3, 5, 8, 13, 21` and was
      based on the full issue/diff rather than a mechanical default.
- [ ] Only authorized paths/hunks were staged.
- [ ] Commit subjects and bodies contain every represented `VES-xxx` key.
- [ ] No `Co-authored-by:` trailer exists.
- [ ] Commit bodies contain real blank lines and no literal escaped newlines.
- [ ] PR claims are supported by complete commit messages in the exact range.
- [ ] PR-body and commit-subject issue-key sets match.
- [ ] Project/Initiative status updates were touched only with separate explicit
      authorization and use complete feature-level descriptions.
- [ ] Linear dry-run/completed issue arrays are nonempty when release sync runs.
- [ ] Validation claims are exact and known.
- [ ] Local and remote branch state was verified after merge.
- [ ] Desktop release work loaded and followed the desktop release skill.
- [ ] Unrelated dirty files remain untouched and are reported.
- [ ] External payload stayed within authorization and omitted secrets and
      unrelated private financial detail.
- [ ] Every external mutation was read back; uncertain writes were inspected
      before retry so no duplicate object or comment was created.
