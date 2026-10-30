# Native OpenAI and ChatGPT connections

Reviewed against official documentation on 2026-10-29. Implementation lives in
`vestry/runtime/chatgpt_auth.py`, `vestry/infrastructure/clients/openai_responses.py`,
`vestry/runtime/providers/openai.py`, and the existing provider registry, model
routing, tool loop, credential API, and AI settings. Both providers use native
Responses requests and the official Python SDK. Neither translates requests
through Chat Completions or another provider adapter.

## Identity, eligibility, and billing

`openai` means an actor-owned Platform API key and Platform API billing.
`chatgpt` means a selected ChatGPT account, its OAuth registration, explicit plan
usage consent, and its subscription limits. Identical model names do not merge
these identities. A quota error, expired connection, unavailable model, or
account switch never selects a paid API key automatically. A bound Vestry user
also never falls back to a deployment-level key.

The repository is AGPL-3.0 and the implemented ChatGPT flow runs only in the
local desktop runtime. The public documentation covers open-source, locally
hosted apps. It directs paid or remotely hosted apps to an interest form; the
repository license alone does **not** establish eligibility for a paid Vestry
distribution. This task has not registered a hosted client, obtained partner
approval, or established a particular account's entitlement. Hosted runtime
sign-in is unavailable; API-key connections remain available there.

First sign-in uses `dynamic_agent_client`, `agent_name_hint=Vestry`, and a durable
`ext_agent_host_id`. The issued callback `client_id` belongs to that ChatGPT
account/workspace and is committed before code exchange. It is reused for
reauthorization. There is no copied Codex client ID, client secret, or partner
API key. The host is the local installation's Vestry-user connection store;
restarts and reconnects preserve its ID. Tokens and the host's wrapping key are
not portable to another device through a Vestry backup.

## Pinned upstream sources and one-to-one comparison

Codex reference: [`openai/codex` at
`8fdf6472955749a731fd9e4b8ffc218e8e80c51d`](https://github.com/openai/codex/tree/8fdf6472955749a731fd9e4b8ffc218e8e80c51d).
Read the [login server](https://github.com/openai/codex/blob/8fdf6472955749a731fd9e4b8ffc218e8e80c51d/codex-rs/login/src/server.rs),
[revocation](https://github.com/openai/codex/blob/8fdf6472955749a731fd9e4b8ffc218e8e80c51d/codex-rs/login/src/auth_revoke.rs),
and [Responses SSE](https://github.com/openai/codex/blob/8fdf6472955749a731fd9e4b8ffc218e8e80c51d/codex-rs/codex-api/src/sse/responses.rs).
Codex-specific credentials, authentication recovery exceptions, deployment
routes, and device-login identity are not a third-party application contract.

The official third-party reference is [`openai/sign-in-with-chatgpt-devkit` at
`0a36fefeb913055c8c7a1a29b63d82b96b2e841a`](https://github.com/openai/sign-in-with-chatgpt-devkit/tree/0a36fefeb913055c8c7a1a29b63d82b96b2e841a).
Reviewed `packages/local/src/{oauth,index,storage,models,responses}.ts` and
[`docs/security.md`](https://github.com/openai/sign-in-with-chatgpt-devkit/blob/0a36fefeb913055c8c7a1a29b63d82b96b2e841a/docs/security.md).
Vestry implements the public protocol in its own Python runtime; it does not
vendor or depend on the DevKit's noncommercial-licensed implementation.

| Official requirement / source | Vestry implementation and evidence |
| --- | --- |
| Native Responses, SDK stream decoding; Codex Responses SSE | `OpenAIResponsesClient`; real SDK with fragmented UTF-8 SSE tests, both streaming and collecting callers |
| Dynamic registration, stable host, issued client ID; public sign-in docs | `start_login`; registration saved before exchange, same issued ID/host reused, no placeholder token exchange |
| PKCE S256, random state/nonce, exact loopback redirect | Bound `127.0.0.1` ephemeral listener before browser link; exact Host/path/state and single-callback checks; code removed from browser history; timeout/cancel closes listener |
| OIDC issuer, audience, signature, nonce and subject verification | Discovered HTTPS issuer endpoints/JWKS, RS256, `iss/aud/azp/sub/exp/iat/nonce`; synthetic RSA claim rejection tests |
| Identity sign-in separate from plan consent | `sharing` requires credentials, connected state, and `chatgpt.tokens.use.direct`; identity-only sign-in offers reconsent |
| OS-backed encrypted storage, no plaintext fallback; DevKit security | Main-process Electron `safeStorage` protects a separate 32-byte wrapping key; AES-GCM binds encrypted state to Vestry owner and provider; Linux `basic_text` rejected |
| Serialize refresh; save rotation before verification; DevKit storage/index | PostgreSQL session advisory lock, dedicated connection reused by independent committed transactions; encrypted pending tokens survive JWKS outage and restart |
| Cancellation cannot lose a consumed rotating grant | Shielded bounded refresh/exchange transaction finishes before cancellation propagates; synthetic rotation/cancellation tests |
| Refresh with issued client ID/resource, no scope; earliest refresh handling | Preserve returned refresh successor, scope reduction and `earliest_refresh_at`; reauthentication on permanently invalid grants; one refresh on 401 before output |
| Disconnect clears local tokens and attempts remote revoke | Bounded revocation retry, local clearing in `finally`, registration retained; UI reports unconfirmed remote revocation |
| Account-specific model discovery | OAuth `/models` uses `models[]`, `slug`, `display_name`, `visibility=list`; cache keys include Vestry owner and active profile, invalidated on switch |
| Public inference endpoint; current preview contract | Fixed `https://api.openai.com/v1/responses`; OAuth array input, developer/instructions, `store:false`, `stream:true`; unsupported fields omitted |
| Function namespaces, local tool execution | Shared snapshot projection wraps functions in `vestry`; tool IDs/arguments retained; existing schema validation, permissions, scheduling, and approval recovery own execution |
| Authoritative completion before successful result/tool dispatch | `completed`, `failed`, `incomplete`, explicit errors, invalid content type, cancellation, and missing terminal are distinct; entire tool-call batch validated before dispatch |
| Stateless history and reasoning replay | Versioned durable continuation retains full input/output, opaque `reasoning.encrypted_content`, instructions and tool results; actor/account/model binding checked after restart |
| Request deadlines, no hidden SDK retries or redirected bodies | Full stream deadline plus HTTP timeouts, redirects disabled, SDK `max_retries=0`; shared loop retry honors nonretryable quota errors |
| No secrets in logs or renderer state | Safe error-code projection; Python SDK minimum 3.41.0; debug-logging regression checks fake prompt/key/output; UI only receives connection metadata and ephemeral authorization link |
| Explicit subscription UX; official UI/UX guidelines | First-use confirmation per Vestry user, separate connection settings, `Using ChatGPT plan` beside model selection, official usage link in settings and usage page |

### Deliberate differences

* The public direct-flow endpoint and dynamic registration replace Codex's own
  product identity and private backend routing. Copying those would not establish
  authorization for Vestry.
* Python/PostgreSQL provide the store and interprocess lock instead of DevKit's
  Node/filesystem implementation. Electron protects the wrapping key, while the
  Python sidecar owns OAuth and inference. The key is passed only in the private
  child environment; no renderer IPC accepts or returns it.
* API-key requests also use `store:false` and durable input replay. This avoids
  provider-retained conversation state and makes restart/approval recovery use
  the same Vestry checkpoint contract. The adapter accepts a prior response ID
  only alongside its matching local continuation; it never sends that ID over
  HTTP for OAuth.
* Reauthorization uses the verified email as `login_hint`, without an ID token
  in the renderer-visible browser URL. The documented account selector remains
  available. This intentionally omits the optional account-selector shortcut.
* Supported product models are GPT-6.1 Sol, GPT-6.1 Terra, GPT-6 Astra,
  GPT-6 Sol, and GPT-6 Luna, checked against each official model page on
  2026-10-30. All support low/medium/high/xhigh/max; Terra, GPT-6 Sol, and
  Luna additionally support `none` (Off). All publish a 1,050,000-token
  context window and 128,000-token maximum output. See the added
  [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra) and
  [GPT-6 Sol](https://developers.openai.com/api/docs/models/gpt-6-sol) entries. OAuth
  choices are the intersection of that tested capability catalog and the
  selected account's discovery response, in the server's order. Unknown or
  hidden models are not presented as supported. Published model metadata does
  not establish entitlement.
* Model pickers show one row per GPT model with its model name only. New
  choices prefer an available ChatGPT subscription over an API key; the active
  model retains its existing provider identity. Credential failures do not
  switch providers. Chat preferences persist only the default mode; the retired
  `enabledModelKeys` whitelist no longer filters the shared catalog, including
  when restoring preferences written before OpenAI support.
* Closed tool schemas use `strict:true` when compatible. Schemas with genuine
  optional/default/freeform semantics explicitly use `strict:false`, retaining
  Vestry's runtime validation instead of changing parameter meaning.
* The shared stream bound is 32 MiB of serialized semantic events, including
  tool/reasoning/terminal replay data. DevKit's text-only example caps accumulated
  text at 16 MiB. Vestry also retains existing local tool approval and audit
  controls; the DevKit paste example is not an agent permission system.
* ChatGPT usage is recorded separately with no fabricated Platform dollar cost
  or Vestry Credit charge. API usage goes through existing usage accounting;
  unknown prices remain unavailable rather than displayed as zero.

## Storage, backup, and recovery

`desktop/src/chatgpt-keystore.ts` runs after Electron readiness. It atomically
publishes encrypted `chatgpt_credential_key.enc` with owner-only permissions and
never replaces an unreadable existing file. The main process supplies
`VESTRY_CHATGPT_CREDENTIAL_KEY` to the Python sidecar. OAuth does not fall back to
the existing file-based BYOK key. API-key behavior and portable backup format
are unchanged. Backups can contain the encrypted OAuth database row but exclude
the OS-protected wrapping key.

If the OS keychain is unavailable, unlock it and restart Vestry. If ciphertext
or the original key is lost, restore the original keychain/key file or a
known-good backup on that host. Sign-in never silently discards the saved
registration or replaces its encryption. Disconnect attempts remote revocation;
an unconfirmed result directs the user to ChatGPT settings. No tokens are saved
in browser storage. Only the owner-scoped first-use notice preference is stored
there.

Refresh uses a dedicated database connection and session advisory lock across
commits. `_read` and `_save` reuse that connection, avoiding a second pool-slot
wait. A caller's business transaction cannot roll back the token successor.
Credentials saved before an identity-verification outage stay unusable until
verification succeeds, including after restart.

## Official protocol documentation

* [Overview and application eligibility](https://developers.openai.com/siwc/token-sharing-open-source)
* [Registration and sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)
* [Accounts and sessions](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)
* [Models and inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)
* [Preview limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)
* [Errors and recovery](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery)
* [UI/UX guidelines](https://developers.openai.com/siwc/ui-ux-guidelines)
* [Responses migration and continuation](https://developers.openai.com/api/docs/guides/migrate-to-responses)

## Verification record

Commands use `/workspace/Vestry`, branch `work`, with `source venv/bin/activate`
for Python. All credentials used in automated tests are synthetic. Logs below
are local task artifacts in `/tmp`; no successful mocked check establishes
live account entitlement, subscription billing, packaged Keychain access, or
external application eligibility.

| Check | Recorded result |
| --- | --- |
| Final combined backend regression: native/OAuth/router, credentials, model routing, tool loop, approval/restart, backup and import boundaries | 338 passed, 12 skipped, 4 deselected; `/tmp/vestry-openai-regression-final.log` |
| Network-enabled local PostgreSQL, OAuth loopback and synchronous credential-router acceptance | 37 passed in 4.41s; `/tmp/vestry-openai-network-acceptance.log`. Includes all 12 previously skipped database cases, the loopback callback, 4 credential-router cases and 20 repeated OAuth cases. The two runs together cover 355 distinct passing backend cases |
| Selected permission/restart recovery and import boundaries | 31 passed, 10 skipped, 1 environment failure (missing PostgreSQL binaries); `/tmp/vestry-openai-resume.log` |
| Desktop safeStorage adapter with synthetic encrypted provider | 5 passed; `/tmp/vestry-openai-keystore-direct.log` |
| Backup encryption and portable state, including OAuth key exclusion | All 14 passed in the final combined regression |
| Frontend settings, account controls, model isolation and usage contract | 57 passed, 8 files; `/tmp/vestry-openai-ui-final3.log` |
| Full frontend TypeScript | 52 errors, identical file/error-code counts to clean HEAD; no added errors; `/tmp/vestry-openai-tsc-final2.log` |
| Full backend collection | 6815 collected, 6 collection errors; clean HEAD 6768 collected with the same 6 errors. Two obsolete imports, four missing optional `typer` dependency failures |
| Full Ruff check | 974 existing diagnostics; clean HEAD 976; no added diagnostics. Task-owned Python files pass; unchanged app.py findings remain |
| Full Ruff format check | 255 files need formatting; clean HEAD 256. Task-owned Python files pass except unchanged existing app.py formatting |
| Repository hygiene and whitespace | Passed |
| OpenAPI and dependency contracts | Fresh backend OpenAPI equals checked-in export; desktop dependency lock matches offline locked export including hashes |

The four deselections in the final combined run include two Voyage verification tests
that also fail at clean HEAD (`Unsupported provider: voyage`) and the real
loopback callback test requiring socket access, plus the import-boundary case
that requires missing PostgreSQL binaries. The 12 skips were 10 PostgreSQL-backed
proposal recovery cases and 2 OAuth PostgreSQL cases. All 12 and the loopback
callback subsequently passed with network permission. Assertions were retained.
An added usage-page fixture now includes the backend-required
`monthly_token_limit`; full schema regeneration exposed that stale fixture.
Generated interfaces were regenerated from the entire canonical schema, which
also refreshes previously stale non-OpenAI routes. Two consumers now import
their canonical generated model instead of deleted stale helper definitions.

### Remaining live and environment acceptance

The disposable database tests in `tests/test_chatgpt_auth_postgres.py` used
`VESTRY_OPENAI_TEST_DB_DSN` pointing only to localhost database
`vestry_openai_test`. They cover independent commit after outer rollback and
two processes refreshing the same grant with a one-connection pool. They must
not target a production database. The two OAuth PostgreSQL tests and all ten
proposal recovery cases passed against `vestry-openai-test-db` on loopback
port 55439. The bounded network acceptance command was:

```sh
source venv/bin/activate
VESTRY_OPENAI_TEST_DB_DSN=postgresql://vestry_test:vestry-test@127.0.0.1:55439/vestry_openai_test \
VESTRY_TEST_POSTGRES_DSN=postgresql://vestry_test:vestry-test@127.0.0.1:55439/vestry_openai_test \
timeout --signal=TERM --kill-after=2s 45s pytest -q \
  tests/test_chatgpt_auth_postgres.py tests/test_chatgpt_auth.py \
  tests/test_provider_credentials_router.py tests/test_proposal_frontier_resume.py
```

The displayed database credentials are synthetic and belong only to this
disposable test container. The permission call for
`timeout --signal=TERM --kill-after=2s 8s docker rm -f vestry-openai-test-db`
returned `aborted by user` without execution output after 9227.5 seconds.
Cleanup is **uncertain**, not confirmed or reported as denied. The command was
not resubmitted. Verify container existence before any further cleanup action.

The environment also restricts loopback sockets used by the OAuth callback and
synchronous TestClient's worker wakeup. MockTransport tests retain the real
OpenAI SDK and set only its cached platform metadata, avoiding an unrelated
SDK thread-pool probe. Production code is unchanged for that probe. ASGI tests
use AsyncClient/ASGITransport directly.

Live acceptance still requires an eligible ChatGPT account granting plan usage,
a separately supplied OpenAI API key, permission for any billable inference,
and an authorized packaged-app test on its target OS. No real OAuth grant,
registration, persistent OS credential, paid request, packaging, signing,
publication, or deployment was performed by this task. Packaged signing
identity, locked/denied Keychain behavior, upgrade access, and external browser
return must be tested on the target desktop; synthetic keychain tests cannot
establish those properties.
