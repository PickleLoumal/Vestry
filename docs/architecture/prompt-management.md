# Managed runtime prompts

Vestry manages the shared system prompt, Daily insight and Budget insight in
Langfuse. Cloudflare Workers distributes a fixed, public set of prompt texts;
project credentials and financial data never cross that distribution boundary.
The implementation targets Langfuse Hobby and Workers Free, including the
SQLite-backed Durable Objects available on Free. It does not enable tracing,
subscribe to a paid plan, or deploy the rest of the backend to Cloudflare.

## Ownership and execution

`vestry/prompts/prompts.yaml` owns identities and bundled defaults. Only these
three identities are remotely managed under contract `1`. Langfuse displays all
three at the project root; durable runtime IDs remain stable across this move:

| Langfuse name | Runtime ID |
| --- | --- |
| `unified-system-v1` | `strategist/unified-system-v1` |
| `daily-v1` | `insights/daily-v1` |
| `budget-v1` | `insights/budget-v1` |

`langfuse_name` in the registry owns provider naming. The Worker reads only those
root names and translates them to the stable runtime IDs in its response.
`services/prompt-distributor/src/contract.json` is the distribution allowlist;
a regression test checks its names, variables and identities against the registry.
Langfuse versions must be text prompts with `config.vestry_contract: 1` and the
selected release label. Runtime always reads `production`, never implicitly
`latest`. Creating a new draft does not publish it. Moving `production` to an
older immutable version rolls back; lower version numbers are intentionally
accepted. Content digests also detect changes in resolved composed prompts.

The remote body replaces the system identity fragment. Runtime permissions,
account context, tool schemas, date, loaded skills and output contracts retain
their existing code owners. No remote model, tools or execution config is applied.
`IntentContractSnapshot` already persists the exact assembled system prompt and
hash, so admitted turns and permission resumes retain their original bytes.
Subsequent turns read the active revision synchronously, without network calls.

Insights retain the direct low-mode model call and existing Automation queue,
lease, retries and occurrence deduplication. Their instruction and provenance
are captured together. Online owners are reconciled after prompt updates;
changed definitions enqueue new occurrences for the visible daily week and
monthly budget. Already executing occurrences retain their snapshots. Previously
published content remains visible while replacements run. A system-only edit
does not regenerate insights. Failed owner reconciliation retries independently.
A stale presence callback must not restore an older instruction over a new one.

Both insight prompts require qualitative analysis, without numbers in title/body,
and leave the angle, order and length to the evidence. Remote management is not
an additional model-output validator and does not claim to guarantee semantic
quality or numeric compliance for every generated response.

## Distribution and updates

The Worker routes only these paths:

| Path | Purpose |
| --- | --- |
| `GET /runtime/prompts?contract_version=1&label=production` | Full validated bundle or `304` using ETag |
| `GET /runtime/prompts/events?contract_version=1&label=production` | Read-only WebSocket revision notifications |
| `POST /runtime/prompts/webhook` | Signed Langfuse prompt-version events |
| `POST /runtime/prompts/receipts` | Authenticated metadata-only installation and use receipts |
| `/admin/` | Operator dashboard; data requires a management session |
| `/admin/api/*` | Directory, devices, versions, publish/rollback and audit APIs |

A single stable Durable Object, `contract-1:production`, owns the validated set,
checksummed durable storage, refresh coalescing and connected subscribers. It
commits the complete fetched set before publishing its revision. Invalid,
partial, missing-label or unavailable upstream reads retain the previous verified
set and expose stale status in `X-Prompt-Source-State`; they never select another
label. Cloud persistence failures do not acknowledge successful publication.

Webhooks verify HMAC-SHA256 over `timestamp.raw_body` using Web Crypto, check a
five-minute timestamp window, then reread current labels. Event payloads are
never installed. Duplicate/reordered events therefore cannot revert a release.
A label move emits both gaining/losing events; concurrent invalidations request
a follow-up read. Failed refresh returns `503` so Langfuse can retry. Cron also
reconciles every minute to recover missed webhook delivery.

WebSocket subscriptions use Cloudflare hibernation. There are no per-client
application timers on the server. Protocol pings are handled by Cloudflare
without waking the object. Every connection receives the current revision,
closing the fetch/subscribe race. Subscribers carry no user identity or financial
data. The object bounds connections to ten thousand; excess clients retain HTTP
reconciliation. HTTP responses are `no-store` to avoid CDN/edge cache delaying a
rollback. Prompt texts themselves are public client resources, not secrets.

Desktop maintains a persistent last-verified copy under
`$VESTRY_DATA_HOME/cache/prompts`, isolated by endpoint, release label and contract.
Checksummed files are replaced atomically after validation. Startup loads disk
without waiting for the network; an empty or corrupt cache uses bundled defaults.
Network failures do not delete the last verified copy. Reads are memory-only.
Background clients use bounded responses, timeouts, exponential retry with
jitter and `Retry-After`, and close sockets/tasks at application shutdown.

A connected client responds to revision notifications immediately, with a
five-minute reconciliation check. If WebSockets are unavailable, HTTP checks
run every minute by default. Reconnect uses bounded backoff and compares the
current revision. “Online update” means the next admitted model request uses the
new revision after sync; an already generated insight still needs a model run.
Webhook/network/model latency is not a zero-latency guarantee. Without a configured
webhook, cloud reconciliation can take approximately a minute plus network time.

## Compatibility and releases

Contract `1` has a fixed allowlist and template-variable contract. A breaking
prompt/API change requires a new contract and a distinct Durable Object and
route/query handler while keeping contract `1` available for existing desktops.
Do not replace the v1 allowlist in place. Prompt text changes within this contract
need no desktop release after clients have received this integration. Existing
installed clients without this code still require an application update once.

Langfuse labels are per prompt, not an atomic cross-prompt release transaction.
The three prompts are independent consumers. The distributor activates a fully
validated fetched set atomically, but does not claim transactional multi-prompt
publishing in Langfuse. Review and publish related edits deliberately. Hobby does
not provide protected labels: restrict project collaborators. The management
Worker now needs a project write key for explicit operator publication; keep it
only in Cloudflare Secrets and the local operator environment. Desktop artifacts
contain neither Langfuse credentials nor the administration credential.

## Operator workflow

Activate the repo environment before using the release utility:

```sh
source venv/bin/activate
python -m vestry.prompts.manage status
python -m vestry.prompts.manage seed
```

`seed` validates existing identities and previews creation of missing prompts.
`seed --apply` initializes missing identities from bundled content with the
chosen label and reads them back; it never replaces existing online content.
`LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`), `LANGFUSE_PUBLIC_KEY` and
`LANGFUSE_SECRET_KEY` are read from the existing settings environment.

Edit a prompt in Langfuse, preserve `config.vestry_contract`, evaluate the draft
against representative synthetic cases, then move `production` to that version.
The same explicit operation supports promotion and rollback:

```sh
python -m vestry.prompts.manage label --prompt daily-v1 --version 3
python -m vestry.prompts.manage label --prompt daily-v1 --version 3 --apply
python -m vestry.prompts.manage label --prompt daily-v1 --version 1 --apply
```

The utility validates the target with the other currently released prompts
before changing labels, then checks the canonical read-back. Versions are never
deleted for rollback. Review human/model output quality separately from transport
compatibility; an invalid stylistic edit can be compatible yet undesirable.

For Cloudflare, from `services/prompt-distributor`:

1. Authenticate Wrangler in an interactive terminal. Keep the account on Free.
2. Configure Worker secrets `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and
   `LANGFUSE_WEBHOOK_SECRET` using Wrangler secret input (not source files).
   Use the Langfuse webhook signing secret for the latter; do not reuse an API key.
3. Deploy the reviewed Worker and its SQLite class migration. `PROMPT_LABEL` and
   `LANGFUSE_BASE_URL` are ordinary non-secret bindings in `wrangler.jsonc`.
4. In Langfuse Prompts → Automations, configure created/updated/deleted events
   for these three names to the Worker's `/runtime/prompts/webhook`. Langfuse's
   current public OpenAPI does not expose creating this UI automation; dashboard
   configuration is an explicit setup step. Polling reconciliation works before
   the webhook exists, but does not satisfy immediate push acceptance by itself.
5. Validate signed webhook delivery, current ETag, online update, rollback and
   reconnect against the deployed Worker before switching desktop clients.
6. Set the GitHub release variable `VESTRY_PROMPT_BUNDLE_URL` to the verified
   Worker's HTTPS `/runtime/prompts` URL. `prepare-public-app-config.mjs` requires
   and validates it; the public app config includes only this URL and release label.
   Local dev can set `VESTRY_PROMPT_SOURCE=proxy` and the same URL, or use
   `desktop/config/app-config.json`'s `prompts` section.

The Electron host passes this public config to the Python sidecar. Project API
credentials are not included by the release-config generator. Direct Langfuse
mode is rejected by the desktop runtime. Do not package a `.env` with secrets.
No account upgrade or payment is part of these commands.

Workers Free and Durable Objects Free have separate request/storage/compute
limits. Watch account usage; daily request budgets are not the number of users.
Hibernation avoids continuous idle compute, and one cloud cron avoids each client
fetching Langfuse repeatedly. Quota exhaustion keeps clients on verified local
content and cannot guarantee that a new release reaches them until service returns.

## Verification recorded on 2026-10-22

- Root-name cleanup: archived 17 old identities / 32 versions, copied the three
  managed prompts to `unified-system-v1`, `daily-v1`, and `budget-v1` with their
  complete version/label history, then removed the 14 legacy identities and three
  old-path copies. The API now lists exactly three root prompts and no folders.
  Archive and deletion read-back: `langfuse-before-cleanup.json` and
  `langfuse-cleanup.json` under `artifacts/prompt-management-20261022/`.
  A second live webhook update/rollback probe against `daily-v1` passed before
  deleting the old copies. The compatible bundle digest is unchanged, preserving
  cached clients and durable task identities. Root names are presentation/provider
  names, not a change to the contract-1 response schema.

- Python transport, corruption, timeout/status handling, rollback, durable turn
  snapshots, current system assembly, lifecycle shutdown and insight reconciliation.
- Independent PostgreSQL test database: real Automation persistence, repeat-sync
  deduplication, old run preservation and regenerated occurrences after rollback.
- Workers workerd tests: conditional GET, signed/expired/tampered webhook events,
  invalid bundle rejection, storage corruption, eviction, hibernating WebSocket
  notification, outages and lower-version rollback.
- Real Langfuse project: three initial `production` v1 prompts read back exactly;
  isolated `vestry-integration-validation` label advanced Daily to v2 and returned
  to v1. Disk restart and offline retention passed. `production` remained v1.
  Evidence: `artifacts/prompt-management-20261022/langfuse-acceptance.json`.
- Deployed Worker: `https://vestry-prompts.jiangjiajun2003080.workers.dev`.
  Cloudflare Secrets contain the project credentials and Langfuse webhook signing
  secret; the namespace uses SQLite. No subscription or billing change was made.
- Real Langfuse Automation delivery returned `202` and drove a production-label
  update through the Worker and actual Python WebSocket subscriber in 0.781 seconds;
  rollback took 0.862 seconds in the same probe. The validation draft differed only
  by a trailing newline. Production was restored to the original three v1 texts.
  These observations are transport acceptance, not a latency SLA or model-output test.
  Evidence: `artifacts/prompt-management-20261022/cloudflare-webhook-acceptance.json`
  and redacted `cloudflare-runtime-events.jsonl` in that directory.
- Live conditional GET returned `304`; a fresh offline client restored the updated
  disk cache and retained it on simulated `503`. Live missing/expired webhook
  signatures returned `401`. The one-minute cron is configured and read back via
  Cloudflare API; live scheduled execution subsequently returned outcome `ok`.
- Live deployment exposed workerd rejecting `redirect: 'error'` before network I/O.
  The adapter now uses `manual`, rejects non-success responses, and never follows
  redirects. The upstream mock now constructs a real workerd Request so invalid
  request options are caught locally. Nine workerd tests pass, including redirect
  refusal and safe diagnostic codes; there are 58 unique focused tests in total.
- Local desktop/backend configuration and GitHub release variable
  `VESTRY_PROMPT_BUNDLE_URL` point to the verified endpoint. No desktop build or
  release was performed. Existing installed clients require one application update;
  running processes do not acquire newly written launch configuration automatically.

## Primary references and design decisions

Read against the current provider docs/source rather than relying on an old SDK
cache assumption:

- [Langfuse prompt data model](https://langfuse.com/docs/prompt-management/data-model)
  and [version control](https://langfuse.com/docs/prompt-management/features/prompt-version-control):
  immutable versions, release labels, missing-label behavior and paid protected labels.
- [Caching](https://langfuse.com/docs/prompt-management/features/caching) and
  [Python SDK source](https://github.com/langfuse/langfuse-python/blob/main/langfuse/_client/client.py):
  SDK cache is process memory with stale-while-revalidate. It does not provide
  restart-persistent desktop storage. Vestry's bounded adapter uses the official
  REST API because this owner must persist and distribute validated bundles;
  adding a second SDK cache/telemetry worker would obscure freshness ownership.
- [Public API and OpenAPI](https://langfuse.com/docs/api-and-data-platform/features/public-api),
  [webhooks](https://langfuse.com/docs/prompt-management/features/webhooks-slack-integrations),
  [composability](https://langfuse.com/docs/prompt-management/features/composability),
  [config](https://langfuse.com/docs/prompt-management/features/config),
  [API limits](https://langfuse.com/faq/all/api-limits),
  [access control](https://langfuse.com/docs/administration/rbac).
- [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/),
  [Durable Objects pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/),
  [storage and limits](https://developers.cloudflare.com/durable-objects/platform/limits/):
  SQLite-backed objects are available on Free; this is not the paid legacy KV backend.
- [Hibernation and protocol pings](https://developers.cloudflare.com/durable-objects/best-practices/websockets/)
  and [workerd test APIs](https://developers.cloudflare.com/workers/testing/vitest-integration/test-apis/):
  explicitly cleared fetch timers permit prompt hibernation; eviction tests verify it.
- [workerd request implementation](https://github.com/cloudflare/workerd/blob/main/src/workerd/api/http.c%2B%2B):
  the runtime rejects `error` redirect mode and explicitly recommends `manual`
  with response-status checking, despite the generic Request docs listing `error`.


## Device receipts and administration

Open https://vestry-prompts.jiangjiajun2003080.workers.dev/admin/ and sign in with
`PROMPT_ADMIN_TOKEN` from the ignored `config/.env.local`. The dashboard exchanges
this high-entropy operator credential for an eight-hour HttpOnly, Secure,
SameSite=Strict cookie. It never stores the credential in localStorage. Cookie
writes require a custom header and reject foreign origins. Rotation replaces
`PROMPT_ADMIN_TOKEN` in Cloudflare Secrets and invalidates all existing sessions.
This is one operator credential, not a claim of individual administrator RBAC;
the audit identifies operations, versions, times and outcomes, not named staff.

`control.js` owns SQLite tables inside the existing release Durable Object:
users, latest per-user/device state, receipt changes, observed release metadata
and publication audit. Supabase `/auth/v1/user` verifies every reporting access
token; client-supplied account IDs are rejected. The server-only Supabase secret
also reads the paginated Auth user directory, including accounts that have never
reported. No financial table is read. Directory refresh is coalesced, runs at
most every fifteen minutes through cron/dashboard, and can be requested manually.
Failed directory reads retain the prior directory and expose its stale status.

Desktop `receipts.py` keeps a generated installation ID, per-account monotonic
sequence and latest-state outbox beside the verified prompt cache. Disk writes
are atomic; identical retries are idempotent, reordered receipts cannot replace
newer state, and restoring an older sequence advances past the server's watermark.
Bearer tokens exist only in process memory. The renderer supplies the current
Supabase token through an authenticated local endpoint, verifies the same local
account, refreshes on token events/reconnect, and clears it on logout. Delivery
failures retry with bounded backoff and do not block model execution.

Installation state and model usage are separate:

- **Current** requires a matching release digest and validated prompt metadata.
- **Pending** means a known device reports a different installed release.
- **Failed** means its last receipt reports prompt synchronization failure.
- **Unreported** means the account has no device receipt; version and device
  count are unknown, including old clients without this integration.
- Recent activity means a receipt within fifteen minutes, not proof of a live
  socket. Normal heartbeat is five minutes, with immediate wake on prompt change.
- Model usage changes only after a provider event/response. Chat records the
  revision captured with the admitted prompt and persists it through resumes;
  Insight uses the occurrence's saved `prompt_revision`. Downloading never marks
  a prompt used. The displayed usage time is when that device first reported
  using its most recently used revision, not a full per-inference event stream.

The dashboard supports account/device search, status filters, fifty-row pages,
installed and last-used versions, receipt times, a thirty-second visible-page
refresh (plus manual refresh), the latest hundred receipt
changes per device, and the latest hundred publication audit records. It fetches
immutable Langfuse versions for side-by-side content review; publishing or
rolling back moves `production` only after checking the operator's viewed release
revision. Concurrent local publications are serialized; stale requests fail with
409. Confirmation requires a fresh distributor read. Langfuse's external UI does
not offer a cross-system compare-and-swap transaction, so operators should avoid
simultaneous label edits in both interfaces.

Receipts contain only account ID, generated device ID/name, platform, app version,
prompt IDs/versions/hashes, use times and fixed error codes. The directory adds
account email/display name. Receipt change history is pruned after ninety days;
latest device state is retained until account deletion. Successful directory
reconciliation removes deleted accounts and their associated receipt rows. It
is an operational update channel, independent of optional product analytics.
Financial records, chat messages, model output and user-authored prompts never
enter this control plane. Account identity is server-verified; device state is
reported by the client, not hardware attestation.

### Acceptance on 2026-10-22

The control plane was deployed to the existing Workers Free service. Live HTTP
checks confirmed assets/CSP and protected APIs. An isolated Supabase test identity
progressed from unreported to current, pending after publishing Daily v2, current
after installing it, then current at v1 after rollback while last-used v2 remained
separate. Stale publication and identity override attempts were rejected. Four
receipt changes were stored. The test identity and receipts were deleted and all
three production prompts restored to v1. No real user's ledger or model data was
accessed. Live use metadata was simulated; actual provider hook placement is
covered by Python tests. Evidence is in
`artifacts/prompt-management-20261022/control-plane-acceptance.json`.

At acceptance the real directory contained fifteen accounts and no reporting
devices. All fifteen correctly appeared as unreported. Existing desktop installs
need an application update containing the receipt code before they can report.
No desktop package/release or browser automation was performed. Dashboard DOM
behavior was verified in jsdom, without claiming rendered visual acceptance.


Final dashboard deployment: `880b8554-4224-4e92-a5c8-04c999070f6e`.
Focused validation: 64 Python tests, 14 workerd tests and 22 frontend tests passed;
six database-dependent tests skipped without their isolated test DSN. Targeted
Ruff, Biome and diff whitespace checks passed. Full frontend typecheck remains
blocked by unrelated module errors; none reference the added receipt bridge or
dashboard tests. No staging or commit was performed.

A subsequent authenticated read-back observed the first real Darwin development
installation: all three prompts installed at v1 and Daily insight actually used
at v1. The directory then showed fifteen accounts, one current device and fourteen
unreported accounts. This is runtime receipt evidence from the development client,
not a distributed desktop release. Redacted evidence:
`artifacts/prompt-management-20261022/control-plane-current-state.json`.
