# Vestry Git, Linear, And PR Handoff

Use this companion only after the user authorizes the corresponding Git,
Linear, PR, merge, or release-attribution action. Read the main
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
8. [Merge and sync](#merge-and-sync)
9. [Closeout checklist](#closeout-checklist)

## Authorization And Scope

- Do not stage or commit merely because implementation is complete.
- Do not push, create/edit a PR, merge, publish, or mutate Linear unless the
  user explicitly requests that action.
- Preserve every unrelated dirty file and hunk. Stage only the authorized
  slice.
- Inspect branch, HEAD, status, and the complete relevant diff before mutation.
- Reuse an existing branch, PR, or issue when it already represents the exact
  work. Do not create duplicates.

## Dirty Diff To Linear

Before staging release-tracked work:

1. Partition the dirty tree into independently reviewable product slices.
2. Search Linear for one active exact issue per slice.
3. Use a completed issue only as context unless the user explicitly says the
   new work continues it.
4. Create or update issues before committing when no exact active issue exists.
5. Prefer one commit per issue. A combined commit is allowed only after every
   represented slice has its own issue and every key appears in the commit.
6. When marking a round `Ready to deploy`, update every issue represented by
   the committed diff.

Never create one umbrella issue merely because the user says to commit all
changes. Keep generated API changes separate unless the user requests one
combined commit.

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

If the local agent pipeline injects an author trailer into porcelain commits,
write the already-staged tree directly:

```bash
TREE=$(git write-tree)
PARENT=$(git rev-parse HEAD)
NEW=$(git commit-tree "$TREE" -p "$PARENT" -F /tmp/commit_msg.txt)
git update-ref HEAD "$NEW"
git reset -q
```

For a later commit, use the prior `NEW` as parent. To rewrite only the current
commit while preserving its tree, use `HEAD^{tree}` and `HEAD~1`. Always verify
that `git log -1 --format='%B' | grep -i co-authored` prints nothing.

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
- [ ] Only authorized paths/hunks were staged.
- [ ] Commit subjects and bodies contain every represented `VES-xxx` key.
- [ ] No `Co-authored-by:` trailer exists.
- [ ] PR claims are supported by complete commit messages in the exact range.
- [ ] PR-body and commit-subject issue-key sets match.
- [ ] Linear dry-run/completed issue arrays are nonempty when release sync runs.
- [ ] Validation claims are exact and known.
- [ ] Local and remote branch state was verified after merge.
- [ ] Desktop release work loaded and followed the desktop release skill.
- [ ] Unrelated dirty files remain untouched and are reported.
