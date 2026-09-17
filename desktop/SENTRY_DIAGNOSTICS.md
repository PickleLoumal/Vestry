# Detailed beta error diagnostics — 2026-09-17

The beta now retains original exception descriptions and cause chains, signed-in
account ID and username, operation breadcrumbs, full diagnostic URLs, source
context and paths, React component stacks, request IDs, runtime IDs, model/stage
information, and provider error responses. SDK-native grouping and source-map
identities are preserved. No alternate diagnostic mode or second event pipeline
was introduced.

## Owners and removals

- `packages/telemetry/sentry.ts`: shared JavaScript credential/bulk-payload boundary.
  Removed the context/tag allowlists, message replacement, hand-rebuilt stack and
  debug-image schemas, custom fingerprint override, and route-template matcher.
- `vestry/desktop/sentry.py`: Python send-time consent and event boundary. It keeps
  the SDK's original exception structure, enriches from the existing runtime
  identity scope and structured log record, and reads provider error metadata
  from the live exception. It does not import application settings at module load.
- Deleted `sentry_routes.json`, its exporter, and packaging/OpenAPI export hooks.
- Removed duplicate capture-site consent checks in desktop/sidecar and renderer
  error capture. Each SDK retains its send-time crash-report switch. Product
  metrics retain their independent analytics switch. Defaults remain off.
- The original 2026-09-16 experiment remains in its dated artifact directory as
  historical evidence. The one executable runner now tests the detailed contract.

## Collection fixes found by deeper inspection

1. `structlog` formatted and consumed `exc_info` before stdlib/Sentry saw it.
   The formatter adapter now forwards the live exception to stdlib and formats
   the display copy afterward. This restores cause chains and navigable stacks.
2. SessionActor failures and tool-handler failures were warnings; tool messages
   were also truncated at 500 characters. Actual exceptions now reach error
   capture with stage/run/session or tool/call metadata. Tool outcome semantics,
   retries, permissions, and cancellation are unchanged.
3. React's root boundary received `ErrorInfo` but the entry callback discarded
   it. `componentStack` now accompanies the original error.
4. Generated API and account/auth requests now report handled failures with
   method, URL, status, elapsed time and a request ID. That UUID is sent to the
   backend and returned in `X-Request-ID` on normal/handled responses. Expected aborts and silent auth probes
   remain excluded from error reporting. Non-JSON auth/API error responses are
   read once and retained; the former JSON-then-text attempt consumed the body.
5. Product events now also become error breadcrumbs even if analytics is off.
   Chat terminal breadcrumbs include session and run identity; ordinary SDK
   click/navigation/network breadcrumbs retain their original detail.
6. Renderer identity follows authenticated state and reaches Electron through
   trusted IPC. On account change, SDK **isolation-scope** breadcrumbs and last
   event ID are cleared, as is the recent feedback event list. Resetting the
   installation ID does not replace a signed-in identity.
7. The SDK-native ASGI request scope isolates concurrent users. An additional
   candidate scope was rejected after it lost user/request context during
   automatic exception capture; the final middleware reuses the SDK scope. Existing runtime context owns
   background run identity; it overrides a stale inherited request identity.
   Legacy development bearer strings are not used as Sentry user identifiers.
8. Electron updater callbacks discarded the original exception. They now pass
   it through to captureException; renderer exits include renderer/backend state.

## Controlled ablation

Source baseline: `f7f57655145a99a41412b5be61304bd6fe41b976`.
Both language boundaries receive the same fixture. Twelve diagnostic assertions
cover original description, username/ID, operation, route, stage, run/request IDs,
React component, model, stack function and source context. Five distinct synthetic
credential values and one bulk-payload marker are negative controls.

| Variant | JS retained / 12 | Python retained / 12 | Credential markers retained | Bulk payload retained |
| --- | ---: | ---: | ---: | --- |
| Baseline | 2 | 2 | 0 | No |
| Restore original exception only | 4 | 4 | 1 | Yes |
| Restore user only | 3 | 3 | 0 | No |
| Restore breadcrumbs only | 4 | 4 | 1 | No |
| Restore contexts only | 4 | 4 | 1 | No |
| Restore extra only | 4 | 4 | 0 | No |
| No filter | 12 | 12 | 5 | Yes |
| Detailed boundary | 12 | 12 | 0 | No |

A separate real Python SDK logging experiment holds the detailed boundary fixed:
original logging processors produce **no typed exception chain or stack**;
forwarding `exc_info` produces **ValueError → RuntimeError with stacks**, retaining
the same run ID. These are specific field/transport experiments, not production
reproduction rates or proof that arbitrary secrets in free text are detectable.

Reproduce without building or sending network telemetry:

```sh
source venv/bin/activate
python benchmarks/sentry_diagnostics/ablation.py
node --test desktop/test/sentry.test.cjs
cd frontend
npm exec vitest -- run src/lib/telemetry.test.ts src/lib/sentryDiagnostics.test.ts
```

Results: `artifacts/sentry-diagnostics-2026-09-17/detail-ablation.json`.
The JavaScript runner transpiles the source in memory; it never loads stale
`desktop/dist` output. Both SDK envelope tests use in-memory transports.

## Retained boundaries and limits

- Original diagnostic text can contain business values or usernames involved in
  an error. Product notices and the data inventory now say so explicitly.
- Credentials in structured fields and recognized credential text patterns are
  redacted. Request bodies, bulk prompt/tool payload fields, frame locals and
  attachments remain excluded. Replay, screenshots, minidumps and profiling
  remain disabled. No financial-write, login, or tool-permission gate is removed.
- SDK event-size and normalization limits still apply (JS strings 16,384 chars,
  normalization depth 8, breadcrumbs 100; Python strings 16,384 chars). This is
  detailed diagnostic capture, not an unrestricted dump of process memory.
- A JavaScript/HTTP operation trail is not an exact replay of user inputs. Import
  parsing and other domain-specific internal milestones require their own event
  producers; restoring the boundary cannot invent those steps.
- This change does not install Sentry in iOS or initialize it for a standalone
  uvicorn backend. It improves the existing renderer/Electron/sidecar pipeline.
- No production event was sent, no package built, no release uploaded, and no
  Sentry server-side setting changed. Real ingestion, uploaded source-map
  resolution and a packaged failure remain release acceptance checks. Already
  discarded historical error data cannot be recovered.

## Verification completed

- Python: 137 passing tests across diagnostics, send-time consent, launcher,
  logging, release contracts, loop, tool scheduler and auth migration contracts.
- Frontend: 43 passing tests across telemetry, real SDK envelopes, HTTP clients,
  auth transitions, privacy settings and the root error boundary.
- Shared JS/Electron boundary: 5 passing source-level tests.
- Frontend desktop-release TypeScript check and Electron TypeScript check pass.
- Ruff checks for the rewritten Python boundary/experiment/tests and Git diff
  whitespace checks pass.
- `synthetic-example-event.json` in the dated artifact directory is an in-memory
  SDK event suitable for reviewing the final payload shape, not a user incident.
- Existing generated privacy PDFs were not rebuilt; their editable source was
  updated. Other concurrent workspace edits were preserved and are not part of
  this diagnostics change.
