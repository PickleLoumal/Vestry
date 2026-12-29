# Release preflight, Git and PR

## Scope Inventory

Start with read-only evidence:

```bash
git status --short
git branch --show-current
git log -5 --oneline
git diff HEAD --stat
git diff --cached
git diff
gh pr list --state open
gh run list --workflow desktop-beta.yml --limit 10
```

Classify every path as current release work, pre-existing work, generated
output, or local noise. Preserve unclassified files. Explicitly confirm
user-requested hidden or removed UI remains unchanged when such a constraint
exists.

Follow the [Git handoff](../../vestry-workflow/release-handoff.md) for slice
boundaries, full commit messages and PR evidence. For publication, compare
the previous verified source tag with the intended source SHA. Check the
[release notes](../../../../desktop/RELEASE_RUNBOOK.md#release-evidence)
against that range before dispatch.

For a strictly read-only audit, do not `fetch`, `pull`, switch branches, or
write refs. Compare the local checkout with `git rev-parse` and the remote with
`git ls-remote` or GitHub APIs.

## Commit and PR Sequence

Apply each step within the user's requested scope.

1. Run targeted checks for the slice.
2. Stage only owned paths or hunks and inspect the staged diff.
3. Use a Conventional Commit subject, blank line, and readable `-` bullet
   body. Do not add a `Co-authored-by:` trailer.
4. Push the authorized branch and open the reviewed PR into `main` (use
   `dev` as head for a dev release). Include the scope and exact validation.
5. Wait for required checks and review, then merge with repository policy.
6. Fetch and fast-forward local `main` without disturbing unrelated work.
7. Preserve `dev` and independent branches. Remove only authorized merged topic branches.

Never combine branch cleanup with broad globs. Resolve every target first.

## Release Preflight

Confirm:

- `main`, `origin/main`, and the intended source SHA agree.
- `VERSION`, desktop package/lock, Python metadata, and packaged version agree.
- `vX.Y.Z` is absent or already points to this exact SHA.
- `PickleLoumal/Vestry-Releases` is public.
- `desktop/build/icon.png` is the required 1024×1024 production icon.
- `desktop/build/app-update.yml` is included in signed resources and targets
  the public release repository.
- required Apple, signing, Sentry, Supabase, and release-repository secrets
  exist without printing them.
- the dedicated `[self-hosted, macOS, ARM64, vestry-release]` runner is online.
- `VESTRY_RELEASE_ROOT` is a writable external `/Volumes/...` path with
  restrictive permissions.
- no concurrent release workflow for the same branch is active.
- beta/stable channel and rollout percentage are explicit.

The full workflow is authorized only when the user explicitly asks to build or
release. Do not start it as routine validation.

## Dispatch Record

Capture and retain:

```text
version
tag
source SHA
channel
rollout percentage
workflow run ID and URL
run attempt
state directory
archive SHA-256
Apple submission ID
submission timestamp
```

Do not infer these identifiers later or replace one with a newer run without
an explicit state transition. Resolve the actual run attempt from Actions
metadata; never assume attempt `1`.
