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
- Treat issue creation/editing, estimates, state transitions, comments,
  Project/Initiative status updates, PRs, releases, and pushes as separate
  mutation surfaces. Authorization for one does not imply authorization for
  another.
- A request to slice a diff, map it to Linear, and commit authorizes the issue
  mapping and commit only. Do not create or edit a Project/Initiative status
  update unless the user separately asks for it. `No update` is an explicit
  prohibition.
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
7. When marking a round `Ready to deploy`, update every issue represented by
   the committed diff.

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

### Estimates

Use Vestry's exact Fibonacci estimate scale and no other values:

```text
0, 1, 2, 3, 5, 8, 13, 21
```

`0` is a real estimate, not the absence of an estimate. Use `null` or omit the
field only when the issue should remain unestimated. Before assigning or
correcting estimates, inspect this workflow first, then read the complete issue
and the represented diff/spec. Judge end-to-end implementation, migration and
compatibility risk, cross-layer coordination, and proportional validation; do
not estimate from file count, title length, or a generic 1-5 scale.

When asked to estimate recent unestimated Product issues, scope the query to
Product and the requested recent window, preserve every existing estimate, and
inspect each matching issue before assigning one of the allowed values. Do not
bulk-fill the same value merely because issues were created together.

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
- After a successful issue-bearing commit, record the exact commit hash and
  known validation results on the mapped Linear issue when issue mutation was
  authorized. Do not change its workflow state unless the user also requested
  that transition.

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

- [ ] Every changed slice maps to the correct active issue.
- [ ] `New diff` used the working tree against current `HEAD` unless another
      range was explicitly requested.
- [ ] Every assigned estimate is one of `0, 1, 2, 3, 5, 8, 13, 21` and was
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
