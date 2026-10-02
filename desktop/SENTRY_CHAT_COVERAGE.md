# Chat error occurrence coverage — 2026-09-28

The previous implementation retained detailed events **after capture**, but
missed several handled failures before they reached Sentry. This change repairs
those capture boundaries. It does not establish production delivery or change
the user's crash-report consent.

## Findings and changes

| Boundary | Previous behavior | Current behavior |
| --- | --- | --- |
| Tool scheduler | Exceptions logged separately; every completed outcome logged at INFO. Timeout, dependency failure, returned `error: true`, rejected input/output could stay invisible. | One completion diagnostic per outcome; failed outcomes use ERROR, retaining the live exception when one exists. |
| Tool details | Outcome preview omitted the error explanation and call correlation. | Error summary/details, tool/call ID, provider turn, runtime session/run/user/provider/model; returned errors retain error message, exit code, execution ID and stderr where supplied. Arguments and entire results are not copied. |
| Recovered Python failures | Default Sentry logging threshold ERROR; many warnings only used `str(exc)`. | WARNING and above become events. Existing log processor preserves the active exception for warning/error logs unless explicitly disabled. |
| Renderer | Content-based Dedupe could discard a separate occurrence with the same message/stack. | Remove that integration; error sampling explicitly 100% in renderer, Electron main and sidecar. Electron main has no default Dedupe integration. Server issue grouping remains. |
| Chat WebSocket | Protocol failures only incremented counters; schema warnings were development-only and suppressed after 50 distinct messages. Caught RPC errors and disconnects lacked diagnostics. | Report malformed envelopes, contract violations, RPC errors (including subscription errors), connect/send failures and unexpected closes with correlation. Preserve cursor, reconnection and rejection behavior. |
| Structured logs | Stringified duplicate log payloads bypassed structural bulk-field removal in logentry and breadcrumbs. | Keep a stable event name plus structured, scrubbed fields; group tool failures by default grouping + tool + error code, without grouping by call ID. |

The two tool execution branches now share one exception/outcome conversion
path; the separate output-conversion wrapper and exception-only reporting path
were removed. Live exceptions stay in the transient scheduler result, outside
persisted tool outcomes. Existing fatal runtime errors still propagate to the
run's exception owner. Server tool failures are not recaptured when the client
replays their historical events.

## Controlled experiments

Occurrence baseline: `72d3f1b1cde0cdf4e689e401be466c072c7deed0`.
The actual scheduler and actual Sentry SDK run against in-memory transports;
there is no network transmission. Consent is enabled only inside the tests.

| Experiment | Control | Changed variant |
| --- | --- | --- |
| Six tool failure cases: exception, timeout, dependency, returned error, invalid input, serialization | 1/6 emitted an event; that event lacked call-ID tags | 6/6 emitted exactly one event per invocation, with tool/call/run identity; actual exceptions retained stacks |
| Recovered warning threshold | ERROR: 0 events | WARNING: 1 event, including original exception stack and attempt |
| Two separate JS errors, same message/stack, distinct request IDs | Dedupe enabled: 1 event | Dedupe removed: 2 events |
| Repeated invalid runtime contracts | Source had development-only logging with suppression | 52/52 diagnostics observed by the capture owner; cursor remained unchanged |
| Tool success / permission denial | No error event | Still no error event |
| Unexpected / intentional WebSocket close | — | Unexpected close reports code/reason; intentional close remains quiet |
| Detailed-field filter ablation, Python and JS | No filter: 12/12 diagnostic markers, **5 credential markers and bulk content exposed** | Current filter: 12/12 diagnostic markers, zero credential/bulk markers |

The final field-filter experiment reruns the older pinned fixture baseline
`f7f57655145a99a41412b5be61304bd6fe41b976`; it is distinct from this change's
occurrence baseline. Removing credential and bulk-field protection produced no
diagnostic gain in that fixture, so those boundaries remain. Consent, financial
write approval, tool permissions, cancellation and SDK recursion protection also
remain; they are not substitutes for recording real failures.

## Verification

- Backend: **129 passed**, including scheduling/cancellation/permission behavior,
  actual SDK envelopes, identity isolation, consent, startup and release contracts.
- Focused frontend: **60 passed**, covering telemetry, actual SDK Dedupe ablation,
  WebSocket diagnostics, HTTP capture and auth-client behavior.
- Shared Electron scrubber: **5 passed**, transpiled directly from source in memory.
- Renderer desktop-release typecheck and Electron `tsc --noEmit`: passed.
- Focused Python lint and patch whitespace checks passed. `vestry/logging.py`
  retains the same 13 pre-existing lint findings as the pinned baseline; no new
  lint finding was introduced in that file.
- Extended frontend: **94 passed, 3 failed**. An in-memory Vite loader substituted
  the pinned baseline `ws.ts` and `telemetry.ts` without modifying the working tree;
  the same three failures reproduced (34 passed / 3 failed in those two suites).
  Two expect old terminal telemetry payloads without run/session IDs; one supplies
  web-search activity details incompatible with the current runtime contract.
  Their unrelated expectations/contracts were left unchanged.

Evidence: `artifacts/sentry-coverage-20260928/` contains `baseline.xml`, `after.xml`,
`frontend.xml` (final run, including the 60 focused passes),
`frontend-focused.xml` (earlier 57-test run), `frontend-baseline.xml`,
`frontend-baseline.log`, `logging-lint-baseline.json`, and `detail-ablation.json`.

Reproduce current verification from the repository root:

```sh
source venv/bin/activate
pytest tests/orchestrator/test_tool_diagnostics.py tests/orchestrator/test_tool_scheduler.py tests/test_sentry_diagnostics.py tests/test_desktop_serve.py tests/test_desktop_release_contract.py -q
python benchmarks/sentry_diagnostics/ablation.py --output artifacts/sentry-coverage-20260928/detail-ablation.json
node --test desktop/test/sentry.test.cjs
cd frontend
npm exec vitest -- run src/lib/telemetry.test.ts src/lib/sentryDiagnostics.test.ts src/shared/api/__tests__/ws.test.ts src/shared/api/fetcher.test.ts src/lib/userClient.test.ts
npm run typecheck:desktop-release
cd ../desktop
npm run typecheck
```

## Finding a failure in Sentry

Once the updated app is running with valid DSNs and crash reporting enabled:

- Sidecar tool failures: `log_event:tool_invocation_completed level:error`.
- Narrow by `tool_name`, `call_id`, `run_id`, `session_id`, `error_code`, `provider`
  or `model`. Read `contexts.log` for the outcome and returned failure details;
  real exceptions additionally have their original cause chain and stack.
- Include `level:warning` when reviewing recovered retries/degradations.
- Renderer transport failures use `error_code:chat_ws_protocol_invalid`,
  `chat_ws_request_failed`, `chat_ws_disconnected`, `chat_ws_connect_failed`, or
  `chat_ws_send_failed`. Request/session/run identifiers supplied to the common
  capture function are also tags, with full operation metadata in context.
- Repeated events can share a Sentry issue. Inspect its event occurrences rather
  than expecting every call to create a separate issue or email notification.

No package, release, production error injection or cloud configuration change
was performed. Sentry project filters, quotas, alert frequency, network delivery
and uploaded release source maps were not verified. Existing event-size/depth
limits and disabled offline persistence still apply. A process killed before
delivery, an unlogged swallowed exception, or an unavailable network cannot be
proven observable by these offline tests.

SDK references: [Python logging integration](https://getsentry.github.io/sentry-python/_modules/sentry_sdk/integrations/logging.html)
and the installed `@sentry/core` Dedupe implementation under frontend node_modules.
