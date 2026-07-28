# Desktop beta observability runbook

The Electron beta keeps ledger, transaction, chat, and RAG content in the local
PostgreSQL databases. Supabase stores authenticated beta feedback, while Sentry
receives allowlisted product metrics, privacy-safe AI usage aggregates, and
scrubbed errors.
Product analytics and crash reports are both off by default. The sidecar and
Electron main process configure dormant Sentry clients at process start so later
preference changes take effect without restarting the app, local database, or
API; their send gates read the main-process-owned consent file immediately
before every metric or crash event. The renderer Sentry client remains
uninitialized until the corresponding purpose is enabled.
Electron native minidumps, screenshots, local variables, source context,
profiling, and persisted offline Sentry envelopes are disabled because those
payloads cannot be reliably scrubbed. JavaScript exceptions and sanitized
renderer-process exit metadata remain covered.

## Hosted projects

1. Confirm the packaged Supabase project matches the region in the published
   notice. The current invited-beta target is United States (AWS us-west-2).
   Treat any later regional migration as a coordinated data and notice change.
2. Preserve the existing Supabase Auth user UUID. The local
   `local_workspace_owner` row rejects a different identity with HTTP 409. Back
   up the Electron data directory before changing the packaged project URL.
3. Create Sentry DE projects named `vestry-renderer`, `vestry-desktop`, and
   `vestry-sidecar`, with 30-day retention and regression alerts.
4. Create private Slack channel `#beta-feedback` and an incoming webhook.

## Supabase deployment

```bash
supabase --version
supabase link --project-ref <beta-project-ref>
supabase db push
supabase functions deploy submit-beta-feedback
supabase functions deploy retry-feedback-notifications --no-verify-jwt
supabase db advisors
```

Set function secrets without committing them:

```bash
supabase secrets set \
  SLACK_BETA_FEEDBACK_WEBHOOK_URL='<webhook>' \
  FEEDBACK_RETRY_SECRET='<random-secret>'
```

Schedule `retry-feedback-notifications` every five minutes in Supabase Cron.
Use `POST` with `x-feedback-retry-secret`. The function sends only metadata to
Slack; the user-authored body remains in `public.beta_feedback`.
Schedule a daily service-role call to `purge_expired_beta_feedback()`. Every
feedback body and its diagnostics receive a hard deletion deadline no later
than 12 months after receipt; foreign-key cascades also remove notification
state. Users can delete their own feedback earlier.

Verify with two authenticated test users:

- direct authenticated inserts into `beta_feedback` are denied; submission is
  accepted only through `submit-beta-feedback`;
- each user can select and delete only their own feedback;
- neither user can read another user's diagnostics or the notification outbox;
- the sixth submission in one hour is rejected.

Only retryable connection failures, relay failures, timeouts, and HTTP 5xx
responses enter the local IndexedDB outbox. HTTP 4xx responses are shown to the
user. The outbox retains at most 20 records for at most seven days; a queued
record that later receives a permanent rejection is marked failed without
blocking later records. Each queued record is bound to the authenticated owner
who created it, so signing into a different account can never submit the first
user's feedback.

## Desktop build

Set these renderer build variables:

```text
VITE_SUPABASE_URL
VITE_SUPABASE_PUBLISHABLE_KEY
VITE_SENTRY_DSN
VITE_SENTRY_ENVIRONMENT=beta
VITE_SENTRY_RELEASE=com.vestry.desktop@<version>
VITE_BUILD_SHA=<git-sha>
VITE_BETA_COHORT=invited-beta
```

Copy `app-config.example.json` to the ignored `config/app-config.json` and set
matching public endpoints. Sentry auth tokens, Supabase secret keys, retry
secrets, and Slack webhooks must remain CI/function secrets.

The `.github/workflows/desktop-beta.yml` `Linear Release` workflow owns the
complete release path: immutable tag, signed desktop artifacts, public GitHub
release, and Linear completion. Configure these GitHub Actions secrets before
running it:

```text
SENTRY_AUTH_TOKEN
SENTRY_ORG
SENTRY_RENDERER_PROJECT
SENTRY_DESKTOP_PROJECT
SENTRY_DESKTOP_DSN
SENTRY_SIDECAR_DSN
VITE_SUPABASE_URL
VITE_SUPABASE_PUBLISHABLE_KEY
VITE_SENTRY_DSN
CSC_LINK
CSC_KEY_PASSWORD
APPLE_API_KEY_P8
APPLE_API_KEY_ID
APPLE_API_ISSUER
RELEASES_GITHUB_TOKEN
DESKTOP_SMOKE_EMAIL
DESKTOP_SMOKE_PASSWORD
```

`RELEASES_GITHUB_TOKEN` must be a fine-grained GitHub token limited to the
public `PickleLoumal/Vestry-Releases` repository with `Contents: Read and
write`. It must not grant access to the private source repository. The source
repository's automatic `GITHUB_TOKEN` cannot publish into a different
repository.

The workflow constructs the public desktop app configuration from the
independent Supabase and Sentry values. Do not store or hand-edit an aggregate
JSON secret. The config builder rejects missing values, control characters,
non-HTTPS endpoints, Sentry DSNs outside the DE ingestion region or a shared
ingestion host, invalid release channels, and non-ARM64 runners.

The packaged updater must read releases without a repository credential.
Publish the DMG, ZIP, and update manifest from a public release repository or
public HTTPS feed; never embed a private GitHub token in the app. Release CI
also requires a reviewed `desktop/build/icon.png` so the default Electron icon
cannot accidentally ship.

The workflow builds and uploads renderer maps while assembling resources, then
runs `npm run dist:sentry` in `desktop/`. That command performs the final
Electron build, injects and uploads its maps, and packages the exact injected
JavaScript without rebuilding it. The workflow rejects any release tree that
contains a `.map`, verifies the code signature, and validates the notarization
staple. `electron-builder.yml` permits certificate discovery and enables
notarization; local builds remain unsigned when signing credentials are absent.

## Release gate

- Configure the updater repository and enable updates.
- Confirm the CI signature and notarization checks pass for the release artifact.
- Test main, renderer, and sidecar failures against the matching Sentry release.
- Block Sentry and Supabase in a network test. Local finance workflows must
  remain usable and feedback must enter the seven-day outbox.
- Inspect vendor payloads for amounts, account names, messages, prompts,
  answers, file paths, tokens, and API bodies; all must be absent.
- Confirm Sentry AI metrics contain only provider, model, scenario, reasoning
  effort, usage kind, token counts, duration, and aggregate cost. Prompt,
  response, tool payload, account-user, session, run, and provider request IDs
  must be absent. Renderer run aggregates may carry only the same random
  installation ID disclosed for product analytics.
