# Desktop beta observability runbook

The Electron beta keeps ledger, transaction, chat, and RAG content in the local
PostgreSQL databases. Supabase provides authentication only. Signed-in users
can send feedback to the renderer Sentry project. The submission includes diagnostic context when the
user selects it. Automatic error diagnostics and product analytics each require
their own saved consent.

The packaged renderer, Electron main process and local Python sidecar are the
three reporting clients. They use the same release and deployment environment
in separate Sentry projects. Standalone public-site, hosted Python and Celery
entry points do not initialize the desktop sidecar SDK.

## Investigating an error

Start with the release and the process that owned the failure. For a chat
session that could not load, open the sidecar event for the original read or
validation exception. For an exhausted connection retry, open the renderer
event. For an unavailable local API, open the desktop event for the underlying
connection error. An HTTP error returned by the running service remains
eligible for reporting by the API client.

Use the event's stack, structured error codes, breadcrumbs and, when available,
its session, run or call ID to follow the operation into the trace. Feedback
links to an error only after the transport confirms delivery for the current
identity. Technical samples carry exception types, error codes, stack coordinates,
and operation metadata. The SDK discards user files, request and response bodies,
free-form log text and attachments before storage or transmission.
Repeated samples from the same release use the throwing
location and cause to identify the failure. Operations with explicit recovery
can report a later recurrence. For counts of retry attempts, use the operation's
breadcrumbs, local logs or persisted attempt records.

When a sidecar startup fails, Electron uses the original Python report if its
delivery was confirmed. If delivery fails, Electron can send its own sample
with the backend stage and state. A runtime trace is exported only when its run
contributed an error sample. Python records token totals at the provider request.
During normal operation Python releases a failed delivery
claim so a later occurrence can report. A one-time Python failure while the
network is unavailable may only appear in local logs. Browser and Electron
error queues retain at most 30 envelopes each. On overflow the next occurrence
can be sampled again. A client that stops between the relay's acceptance and
saving its acknowledgement can send a repeat.

## Local ablation results

Each row uses the same inputs in every configuration. Error counts below refer
to SDK error events. The scheduler and chat rows count application attempts.

| Input | Comparison | Result with this fix |
| --- | --- | --- |
| 100 recoverable warnings and one terminal exception | Capturing warnings sends 101 events. Adding deduplication alone sends 2. | 1 event with the terminal traceback and 100 preceding breadcrumbs |
| One tool defect with 100 different reference IDs | Hashing the rendered exception text sends 100 events. | 1 event with the operation identifiers and stack |
| 40 retryable chat bootstrap failures | Removing the retry limit opens 40 sockets. Reporting on every bounded attempt captures 9 errors. | 9 sockets, one terminal notification and one renderer capture |
| A scheduler database outage lasting one simulated hour | A five-second poll runs 720 times even when the error threshold is raised. | 63 attempts, one SDK error event |
| 80 recoverable tool outcomes and two independent defects | Reporting every failure sends 82 events. | 2 events, covering the program defect and the write with an uncertain result |
| 100 requests to a disconnected local API | The renderer sends 100 events even though every route shares the failed connection. | 1 desktop connection error, zero renderer events. A separate service-generated 503 still reports. |
| One session cannot restore its history for one simulated minute | The original retry path attempts 110 repairs. Raising only the log threshold loses the error. | 2 repairs, one event with the original storage exception |
| Four failed attempts for the same insight job | Reporting each attempt sends 4 events. Raising only the threshold sends zero. | 1 event after the final failed attempt |
| An idle updater loses its network 100 times | The updater receives 100 transient native errors. | Zero events for background connectivity. A signature failure reports once per outage and reports again after recovery. |
| Two windows retry two feedback submissions, then the user switches accounts during the first send | The old outbox calls the transport four times. | One send, with the other submission retained for its owner |
| One terminal sidecar startup failure | Both Python and Electron can report it. | Python owns the exception on a confirmed delivery. Electron provides the fallback on timeout or rejection. |
| A WebSocket opens and never confirms its subscription | The reconnect budget never starts. | The subscription deadline expires, retries are bounded and the terminal failure reaches the renderer. |
| A request fails while the desktop status query hangs | Waiting for the status query also holds up the failed operation. | The HTTP client returns its original rejection immediately and uses the last observed backend state. |
| An upload fails and the server echoes the input | A reproduction attachment can copy the file and response into both offline storage and the next upload. | The network attempt and offline replay carry the technical error, status and stack. Neither contains the input marker. |
| An artifact arrives with a bad digest, or a binary response is interrupted | The reader fails after the HTTP reporting boundary has returned success. | The HTTP client reports the failure once at its actual stage. |
| Repeated quote or skill-file requests fail for different symbols or filenames | Grouping by the concrete URL creates a new sample per input. | The API schema supplies the route template. Sentry receives the template, method, stage and status for grouping at the shared fetcher. |
| An older installation has unsent automatic reports and user feedback | Its queues may hold raw attachments and automatically included feedback diagnostics. | Upgrading clears old automatic reports and preserves the user's feedback text for its original account. |
| The renderer and its workers build the same 78 dependency chunks | Each shared chunk produced two maps pointing to different relative source paths. | Both builds resolve sources from the same output directory. All 78 mappings match. |

Run the SDK, ownership and retry regressions with these commands.

```bash
source venv/bin/activate
python -m pytest -q tests/test_sentry_diagnostics.py tests/test_sentry_event_policy.py tests/test_automation_scheduler.py tests/test_runtime_history_receipts.py tests/test_insight_worker_admission.py tests/orchestrator/test_tool_diagnostics.py
(cd frontend && npm test -- --no-file-parallelism src/main.test.tsx src/lib/sentryTransport.test.ts src/lib/sentryMetrics.test.ts src/lib/sentryVolume.test.ts src/shared/api/__tests__/ws.test.ts src/shared/api/fetcher.test.ts)
(cd desktop && npm test)
```

Production attribution requires the Sentry project, release, billing window and
event counts. Weekly totals combine all installations running during that period.

## Hosted projects

1. Confirm the packaged Supabase project matches the region in the published
   notice. The current invited-beta target is United States (AWS us-west-2).
   Treat any later regional migration as a coordinated data and notice change.
2. Preserve the existing Supabase Auth user UUID. Local profiles, ledgers, and
   chat histories are scoped to that identity; signing into another account
   opens its own data. Back up the Electron data directory before changing the
   packaged project URL.
3. Create Sentry DE projects named `vestry-renderer`, `vestry-desktop`, and
   `vestry-sidecar`, with 30-day retention and regression alerts.

## Feedback delivery

The renderer sends the user’s submission directly to Sentry User Feedback.
An offline submission keeps its original ID in the submitting account's
IndexedDB outbox. The queue holds up to 20 records for up to seven days.
Connectivity failures, timeouts and transient server errors can be retried. Sentry quota rejections end the automatic attempt.
A permanent rejection is visible to the submitting user.

To verify delivery, submit feedback with both automatic collection settings off,
disconnect during delivery, restore connectivity, and check the renderer project
for that submission ID. Switch accounts while the first account has a pending
submission and verify the queue stays with its owner.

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
matching public endpoints. Sentry management tokens belong in CI.
The package only needs the public ingestion keys.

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

The workflow constructs the public desktop app configuration from independent
Supabase Auth, managed-service and Sentry values. Do not store or hand-edit
an aggregate JSON secret. The config builder rejects missing values, control
characters, non-HTTPS endpoints, Sentry DSNs with a missing public key, mismatched DE
ingestion hosts or reused project IDs, and invalid release channels.

The packaged updater must read releases without a repository credential.
Publish the DMG, ZIP, and update manifest from a public release repository or
public HTTPS feed; never embed a private GitHub token in the app. Release CI
also requires a reviewed `desktop/build/icon.png` so the default Electron icon
cannot accidentally ship.

The workflow builds and uploads renderer maps while assembling resources, then
runs `npm run sentry:sourcemaps --prefix desktop` on the Electron build.
It packages the injected JavaScript after uploading its maps. The workflow rejects any release tree that
contains a `.map`, verifies the code signature, and validates the notarization
staple. `electron-builder.yml` permits certificate discovery and enables
notarization; local builds remain unsigned when signing credentials are absent.

## Release gate

- Configure the updater repository and enable updates.
- Confirm the CI signature and notarization checks pass for the release artifact.
- Test main, renderer, and sidecar failures against the matching Sentry release.
- Block Sentry and Supabase Auth in a network test. Verify that local finance
  workflows remain usable and that manual feedback enters the seven-day outbox.
- Inspect the first error envelope for exception types, stack coordinates and
  request/run/call correlation. Induce a failure with a marked CSV or transcript
  and verify its contents are absent from both the wire and offline storage.
  Open feedback and confirm it defaults to message only. Select the optional
  diagnostics, review the displayed snapshot and submit to the test receiver.
- Exercise Sentry category limits and HTTP 429 responses. Confirm that no old
  rejected error is replayed after the limit expires and that a fresh error can
  report. Check that startup discards unreviewed automatic data in legacy queues.
- Exercise a recoverable failure, a terminal failure, recovery followed by a
  recurrence, and delivery after an offline interval. Check both the number of
  delivered events and their evidence. Repeat with crash consent disabled.
- Inspect a serialized AI usage metric for its value, unit, and expected model
  or product dimensions. Verify that its trace ID is independent of the active
  diagnostic trace. Check that metrics from both Python and the renderer omit
  prompt and response content, tool payloads, and account, installation,
  session, run, and provider request IDs, including on renderer queue replay.
