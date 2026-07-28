# Preflight, Git, Linear, and PR

## Contents

1. Scope inventory
2. Linear mapping
3. Commit and PR sequence
4. Release preflight
5. Dispatch record

## Scope Inventory

Start with read-only evidence:

```bash
git status --short
git branch --show-current
git log -5 --oneline
git diff --stat
git diff
gh pr list --state open
gh run list --workflow desktop-beta.yml --limit 10
```

Classify every path as current release work, pre-existing work, generated
output, or local noise. Preserve unclassified files. Explicitly confirm
user-requested hidden or removed UI remains unchanged when such a constraint
exists.

Read every complete commit message in the intended PR/release range. Use that
range, not memory, as the release narrative source.

For a strictly read-only audit, do not `fetch`, `pull`, switch branches, or
write refs. Compare the local checkout with `git rev-parse` and the remote with
`git ls-remote` or GitHub APIs.

## Linear Mapping

Apply `.agents/skills/vestry-workflow/SKILL.md`:

- Reuse an active exact issue or create a Chinese Product/Vestry issue.
- Assign one primary scope label: `frontend`, `backend`, `infra`, or
  `full-stack`; preserve all existing labels when updating.
- Give unrelated slices distinct issues and commits.
- Put each `VES-xxx` key in the branch, commit subject, PR title/body, and
  squash title.
- Keep issue keys as plain Markdown in PR bodies.

Release/CI fixes belong to `infra` unless they also change product runtime
behavior, in which case use `full-stack`.

## Commit and PR Sequence

1. Run targeted checks for the slice.
2. Stage only owned paths.
3. Use a Conventional Commit subject, blank line, and readable `-` bullet
   body. Do not add a `Co-authored-by:` trailer.
4. Push `codex/ves-<id>-<scope>`.
5. Create a PR with exact validation evidence and all Linear keys.
6. Wait for required checks; inspect mergeability and review state.
7. Merge with repository policy.
8. Fetch and fast-forward local `main` without stashing or resetting
   unrelated dirty work.
9. Delete merged branches locally and remotely. Preserve independent branches.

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
