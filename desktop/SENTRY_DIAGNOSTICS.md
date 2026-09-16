# Beta error diagnostics — 2026-09-16

The renderer, Electron main process, and Python sidecar now retain structured
technical diagnoses instead of replacing every exception with `Application error`.
For example, an injected Qwen 403 is reported as `qwen HTTP 403
(permission_denied)`, with the wrapper labelled `Caused by …` and the endpoint
retained as `POST /transactions/suggest-defaults`. This example is a synthetic
failure, not a recovered explanation for the historical Sentry issue.

## Canonical owners

- `packages/telemetry/sentry.ts` is the only JavaScript crash-event boundary.
  Both renderer and main-process `beforeSend` callbacks call it directly.
- `vestry/desktop/sentry.py` owns the sidecar boundary and its send-time consent
  gate. It has no settings imports at module scope.
- `vestry/desktop/sentry_routes.json` contains route templates exported from the
  canonical OpenAPI schema. `just openapi-export` refreshes it; the regression suite
  detects drift. It is included in both the JavaScript bundle and Python package.
- The existing HTTP clients use `httpx.HTTPStatusError` at previously untyped
  HTTP failure sites. DeepSeek's existing structured exception is retained;
  no additional provider exception hierarchy or retry layer was added.

The old `desktop/src/sentry-scrub.ts` file, its build entry, the duplicate renderer
scrubber, and `serve._scrub_sentry_event` are deleted. There are no re-exports,
old-name aliases, version switches, or parallel old/new handlers. The historical
code used by the ablation is read from Git into temporary files only.

Renderer-to-Electron consent migration and cached-consent fallback on IPC failure
are also removed. Electron is authoritative for desktop consent. An installation
with only an old renderer consent record must make a fresh explicit choice.

## Details retained

- HTTP status/category and recognized model provider; network/timeout categories;
  database SQLSTATE; Node filesystem/network codes; fixed JavaScript runtime
  diagnoses and schema-validation category.
- Exception type, module, cause-chain order and handled/group mechanism metadata.
  Unknown free-text exceptions retain their type and triggering function.
- Request method and canonical route, safe HTTP breadcrumb method/status, trace
  identifiers, release/runtime metadata, and structured log-event name.
- Package-relative Python stack paths, safe thread stacks, JavaScript asset URLs,
  source-map debug IDs, line/column numbers and function names. Debug-image file
  references and frames use the same path normalization.

Exception bodies, SQL/bind values, account/chat/prompt contents, cookies/headers,
query strings, locals, machine-directory prefixes, custom contexts, and attachments
remain excluded. Arbitrary provider messages are not interpreted as facts. A
status category narrows the failure; it does not prove a provider's internal cause.
No performance collection, native minidumps, or new telemetry consent is enabled.

## Ablation

Baseline: `907a5f6b69064a5f1a635b958f3208f541c5cc55`.
The experiment executes the old and new boundaries, plus one-field-at-a-time
removals of the new boundary. All events are synthetic and remain local.

| Variant | Python diagnostic checks / 10 | JavaScript diagnostic checks / 11 | Events containing the sensitive marker / 6 |
| --- | ---: | ---: | ---: |
| Original boundary | 0 | 0 | 1 |
| SDK default only (Python) / no application boundary (JS) | 5 | 6 | 5 |
| Restore raw exception messages | 9 | 10 | 4 |
| Restore raw breadcrumbs | 10 | 11 | 2 |
| Restore raw contexts | 10 | 11 | 3 |
| Restore raw stacks | 9 | 11 | 2 |
| Final boundary | 10 | 11 | 0 |

These are counts of selected diagnostic fields, not a success rate over every
possible production failure. The six events include nested-value injection into
otherwise permitted JavaScript context/tag keys; the old key-only filter leaked
that synthetic payload. Scalar validation closes it. Real provider fault injection
separately covers streaming/non-streaming 400, 401, 403, 404, 429, 500 and 503.

The experiments support deleting blanket loss of technical metadata and duplicate
handlers. They do **not** support forwarding raw bodies, breadcrumbs, contexts or
locals. Those removals recovered no necessary information beyond the final scheme
and introduced marker leakage.

Reproduce:

```sh
cd desktop && npm run build && cd ..
source venv/bin/activate
python benchmarks/sentry_diagnostics/ablation.py \
  --baseline-ref 907a5f6b69064a5f1a635b958f3208f541c5cc55
```

Machine-readable results: `artifacts/sentry-diagnostics-2026-09-16/ablation.json`.
There are no production experiment flags. Regression tests also inspect an actual
Sentry SDK envelope through an in-memory transport, including attachment removal
and SDK schema validity. HTTP provider tests use `httpx.MockTransport`.

## Rollout boundary

The changes are local and must be included in the next desktop release. No issue
was closed, no event was sent to Sentry, and no release was uploaded. Server-side
ingestion, uploaded source-map resolution and a packaged beta crash still need
the normal release smoke test. Already scrubbed historical event text cannot be
recovered by this change.
