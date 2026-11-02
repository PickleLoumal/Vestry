# Verification and Closeout

## Contents

1. Required green chain
2. Public release and updater feed
3. Finalization without republishing
4. Cleanup and branch hygiene
5. User handoff

## Required Green Chain

Require success for:

1. unified version and release prerequisites;
2. desktop/frontend release tests and independent dependency audit results;
3. deterministic Python/PostgreSQL runtime checks;
4. Electron build and inside-out signing;
5. Apple Accepted status and stapling;
6. DMG/ZIP generation and checksum metadata;
7. signed app contents, `codesign`, `stapler`, and Gatekeeper;
8. installed DMG verification;
9. packaged embedded PostgreSQL/backend health, authentication, and ledger
   read;
10. installed Electron headless launch, proven by the real native upgrade drill
    for current workflows (the separate legacy launch step applies only when
    present in the tagged source workflow);
11. public Release asset publication;
12. immutable private-source tag;
13. Linear completion and completed recovery-state cleanup.

Do not treat an overall red workflow as a failed binary when the publishing job
is green and only an external closeout integration failed. Diagnose the exact
job, then use the non-publishing finalizer.

## Public Release and Updater Feed

Verify `PickleLoumal/Vestry-Releases` contains exactly the required unit:

```text
Vestry-X.Y.Z-arm64.dmg
Vestry-X.Y.Z-arm64.zip
Vestry-X.Y.Z-arm64.zip.blockmap
beta-mac.yml or latest-mac.yml
appcast.xml
```

The tagged source workflow determines the asset contract. Releases before
Sparkle omit `appcast.xml`; older releases may also omit the ZIP blockmap.

Confirm:

- every asset state is `uploaded`;
- manifest `version` equals the release;
- manifest ZIP URL and size match the published ZIP;
- final handoff runs `audit-release.sh --verify-zip-sha512` to stream the
  anonymous public ZIP through SHA-512 without writing it to disk and compare
  the result with the manifest;
- beta `stagingPercentage` equals the requested rollout;
- beta is a prerelease; stable is a normal/latest release;
- direct asset URLs resolve publicly without repository credentials.
- Sparkle appcast version, archive URL/length and rollout match the release;
  its Ed25519 signature verifies against the public key embedded in the app.

Confirm the private source tag `vX.Y.Z` resolves to the reviewed source SHA.
Never move the tag to a workflow-only follow-up commit.

Resolve PR evidence for the published source SHA without changing Git state:

```bash
gh api repos/PickleLoumal/Vestry/commits/<source-sha>/pulls \
  --jq '.[] | [.number, .title, .html_url, .merged_at] | @tsv'
```

For a pure release audit, PR links are evidence when the published commit came
through a PR. If the commit was created by an explicitly authorized direct
release operation, report that fact rather than inventing a PR requirement.

## Finalization Without Republishing

Use `.github/workflows/desktop-release-finalize.yml` only when:

- DMG, ZIP, and manifest already exist;
- the immutable source tag already exists and is correct;
- build/sign/notarization/publication succeeded;
- Linear sync or recovery cleanup failed.

Supply the published version, published source SHA, channel, original
publishing run ID, and run attempt. The finalizer must verify assets/tag before
syncing Linear and cleaning exact state. It must contain no build, sign,
`notarytool submit`, or `gh release create` path.

When auditing a finalizer run, verify all five recorded inputs in its cleanup
step log: version, source SHA, channel, original publishing run ID, and original
publishing run attempt. Matching only the attempt is insufficient.

## Cleanup and Branch Hygiene

After successful verification:

- require the current release state directory and probe directory to be absent;
- remove exact older Accepted recovery archives only after proving a newer
  release replaced them;
- remove exact manual diagnostic probe directories created by the release
  investigation;
- retain incomplete `In Progress` state/record unless the user explicitly
  authorizes its retirement;
- verify cleanup for the completed source SHA/channel and run/attempt paths;
  another release worker or Apple submission is not a closeout blocker;
- preserve unrelated developer/Homebrew services;
- retain only `main` locally plus remote branches with independent unmerged
  commits;
- delete merged release/fix branches locally and remotely after resolving
  their exact names;
- preserve user dirty files and report them.

Avoid broad cleanup commands, unresolved variables, and globs.

## User Handoff

Lead with the release outcome. Include:

- version, channel, and rollout;
- direct DMG and ZIP links;
- Release page and updater manifest link;
- publishing and finalizer workflow links;
- PR links and final source SHA/tag;
- Apple Accepted duration/submission continuity;
- Gatekeeper, runtime smoke, GUI launch, and updater evidence;
- branch/state cleanup result;
- retained incomplete submission records;
- unrelated dirty files preserved.

Do not say “fully successful” when any required evidence remains unchecked.
