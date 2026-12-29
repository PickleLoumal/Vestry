# Vestry Git handoff

## Planning and scope

Use [ROADMAP.md](../../../ROADMAP.md) for active product goals, priority and
acceptance decisions. For a multi-slice change, state the observed behavior,
the intended outcome, the test that will distinguish them and what is out of
scope. Keep the plan in the handoff unless the milestone itself changes.
Carry a deferred release blocker into the roadmap with a reproduction and an
exit condition. A routine fix can start directly from a failing example.

Use only the operations requested by the user. A commit request includes
staging its slice. Push, PR creation or editing, merge and publication each
need their own scope. For review or proposed commits, leave the index intact
and provide paste-ready text. Keep sensitive data out of Git and PRs.

## Slice review

Start with the working tree including the index and new files.

```bash
git status --short --branch --untracked-files=all
git rev-parse HEAD
git diff --cached
git diff
git diff HEAD --stat
```

1. Record the starting SHA. Distinguish pre-existing commits ahead of the
   upstream branch from this round's edits. Inspect new files separately.
2. Group by independently reviewable behavior. Keep its contract, producer,
   consumer, migration and regression coverage together where coupled. Order
   prerequisite changes first. Give unrelated work its own slice or leave it
   untouched. Avoid splitting a change into temporarily broken layers.
3. For each authorized commit, run the relevant checks and inspect the exact
   staged patch with `git diff --cached` and `git diff --cached --check`.
   Select shared-file hunks with `git add -p` or a reviewed cached patch.
   Preserve an unrelated staged index using an isolated temporary index when
   needed. Never reset or sweep in unrelated work.
4. Record which checks ran against a single slice and which ran against the
   combined tree. Where changes overlap, verify the committed snapshot in
   isolation before claiming independent coverage.
5. After each commit, read `git show -1 --format=fuller --stat` and check the
   patch against its intended scope. At the end inspect the complete range,
   remaining staged and unstaged diffs, and new files against the inventory.

## Commit Contract

Use Conventional Commits with an imperative subject, one blank line,
and readable `-` bullet paragraphs:

```text
fix(subscriptions): derive calendar status from ledger history

- Expose paid occurrence dates from ledger facts instead of UI date guesses.

- Preserve source identity across API projection and generated clients.

- Add focused backend and frontend regressions.
```

- When the regression is traced, include `Regression from: <SHA or feature>`.
- Use actual blank lines between bullet paragraphs. Read the final message
  with `git log -1 --format='%B'` after a commit or amend. Check for literal
  escaped newlines and never add a `Co-authored-by:` trailer.
- Use normal Git hooks. Investigate unexpected rewrites at their source.
- Report each slice by SHA, behavior and validation. A commit remains local
  until the remote ref has been checked after an authorized push.

## PR flow

Resolve the intended base and head to immutable commits. For PRs review both
the incoming commits and the effective change from their merge base.

```bash
git log --reverse --format='%H%n%B' "$base..$head"
git diff --stat "$base...$head"
git diff --check "$base...$head"
```

Verify the push target and all outgoing commits. Push only the requested ref
and read back its SHA. Reuse the matching PR. For an authorized new PR, use
the agreed base and head and default to draft while review is pending.
Check the remote base, head SHA, title, body and URL after writing. If a
write is interrupted, inspect remote state before retrying.

## Release PR Writing

The exact commit range is the source of truth:

1. Resolve base and head.
2. Read every complete commit message in chronological order, including body.
3. Build a domain inventory only from those commits.
4. Read the most recent comparable merged release PR for stable section rhythm,
   never as evidence for absent functionality.
5. Explain represented end-to-end chains rather than flattening commits into a
   changelog.
6. Check scope and validation against the reviewed Git range.

Use this shape unless the current range is materially narrower:

```markdown
## 概要
## 功能
### <product or architecture domain>
## <standalone major surface, when warranted>
## 修复
## 契约、迁移与发布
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

When editing an existing PR, read the current body into a temporary file,
preserve unrelated content and check the prepared file is nonempty and has
the intended sections before passing it to `gh pr edit --body-file`.

## Standup

Use the requested ref and time window. Default to Hong Kong calendar days
for daily reports. Filter by committer time with explicit timezone offsets
and a half-open interval. Read full messages and relevant PRs. Count merged
work once. Keep uncommitted changes separate.

Write in Chinese. Use `Summary` for observable outcomes, `Highlight` for the
most important changes, then nonempty `New`, `Changed`, `Fixed` and `Docs`
sections. Use lists outside the summary. Put the Git range, PR links, exact
validation, unresolved failures and publication state under `Validation`.
Keep branch mechanics and test counts out of the product narrative.

## Merge and release

Before merging, check base, head SHA, required checks, reviews and mergeability.
Use repository merge policy and skip an already merged PR. Verify the resulting
merge or squash SHA is reachable from the target on the remote. Sync local
branches by fast-forward only. Preserve divergent and unrelated branches.

For a desktop release, follow the [release skill](../vestry-desktop-release/SKILL.md)
and [runbook](../../../desktop/RELEASE_RUNBOOK.md). Compare the previous
verified source tag to the reviewed release SHA, including full messages
and the final tree diff. Reconcile `VERSION` and the
[product changelog](../../../frontend/src/pages/ChangelogPage/data.ts).
Keep the original signed source SHA separate from any recovery tooling SHA.

Close with the verified scope, checks and remaining risks. For publication
include the Actions run and attempt, immutable tag target, public assets,
updater feed, channel and rollout read-back, and recovery cleanup result.
