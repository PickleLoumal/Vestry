# Vestry managed inference

The Cloudflare Worker authenticates the existing Supabase session and forwards
provider-native inference. Ledger data, Agent execution, tools and approvals
remain local. Provider credentials are Cloudflare Secrets, never client input.
Hono owns routing, jose owns JWT verification, and the provider SDK owns SSE
parsing. The Worker forwards streams without translating the model protocol.

## Deployment

- Service: `vestry-inference`
- Endpoint: `https://vestry-inference.jiangjiajun2003080.workers.dev`
- Configuration: `wrangler.jsonc`; upstreams are operator-controlled.
- Active provider secrets: `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`.
- AI Gateway: `vestry` in the same account; `CF_AIG_TOKEN` is a Worker Secret.
- OpenAI uses AI Gateway's native OpenAI route. DeepSeek uses the account's
  `custom-vestry-deepseek` provider, whose upstream is `https://api.deepseek.com`.
- TypeSafe requires `TYPESAFE_API_KEY` before its route appears as available.
- GLM, Gemini and xAI cloud routes and platform secrets were removed.
- `placement.region = aws:us-east-1` is a Cloudflare placement hint, not an AWS
  deployment or a static egress IP guarantee.

Run `npm test` for policy/protocol checks. `npm run deploy` publishes the Worker;
provider secrets must be installed with Wrangler secret management, never in
source files. The desktop public config contains only the gateway URL.

## Hong Kong incident — 2026-10-31

Status: **unresolved for Hong Kong without VPN**. Do not report this deployment
as regionally accepted based on a successful US-network smoke test.

Observed on deployment `3cad2ebb-d507-4908-8ea6-cef9e9a530c3`:

- US-origin test: GPT Terra Responses SSE completed, HTTP 200,
  `cf-placement: remote-IAD`.
- Actual desktop request at 07:11:08 UTC / 15:11:08 HKT:
  gateway host confirmed, `cf-ray: a530d8092f6a0890-HKG`,
  `cf-placement: remote-IAD`, HTTP 403,
  `unsupported_country_region_territory`.
- The Worker tail independently recorded the same upstream 403 category.
- Thus local provider-key routing and a missing US placement do not explain
  the remaining failure. US Worker execution does not establish the geography
  OpenAI uses for its access decision.
- Cloudflare documents retained original-client signals in some subrequest
  paths. This is a possible mechanism; the exact signal used by OpenAI has not
  been proven. Do not claim a particular header caused this incident.

The OpenAI adapter preserves recognized rejection codes and logs the actual
transport hostname, Cloudflare placement/Ray and provider request ID. It does
not log request bodies, access tokens or arbitrary provider error messages.

A production resolution needs a provider channel that supports the intended
customer geography and then a real Hong Kong acceptance test. Azure OpenAI is
an official channel to evaluate for Hong Kong businesses; confirm account
eligibility, exact model/deployment availability and API compatibility first.
No Azure resource has been provisioned or configured here. Adding AI Gateway
alone has not been demonstrated to resolve this incident.

References:
- https://developers.cloudflare.com/workers/configuration/placement/
- https://developers.cloudflare.com/fundamentals/reference/http-headers/
- https://developers.cloudflare.com/changelog/post/2026-10-30-byoip-workers-subrequest-context/
- https://help.openai.com/en/articles/5347006-openai-api-supported-countries-and-territories
- https://news.microsoft.com/source/asia/2023/03/23/enterprise-grade-gpt-capabilities-are-now-available-for-hong-kong-users/

## Acceptance boundary

Worker policy tests, managed transport/OpenAI tests, desktop TypeScript checks
and auth/model-picker UI unit tests pass. Cloud smoke tests used temporary auth
users, which were deleted. These do not establish packaged desktop release,
long-running session acceptance, Hong Kong/mainland availability, or billing.

Current rate limiting is a Cloudflare request-rate control, not subscription
billing or a durable per-user spending cap. Paid memberships and authoritative
cloud usage accounting have not been implemented.

## Multi-user backpressure — 2026-10-31

Deployed Worker version: `221a14e7-8012-4d46-84f1-3faad3346b58`.
Two temporary authenticated users completed four simultaneous production SSE
requests (Sol, Terra, Flash, Pro), each with HTTP 200, `response.completed`, and
usage. Both users were deleted. Sanitized evidence:
`artifacts/provider-concurrency-20261031/parallel-streams.json`. This is a smoke
test, not a capacity stress test or proof of behavior at the provider ceiling.

Actual production Responses calls with the platform key returned these headers:

| Model | Requests/minute | Tokens/minute | Evidence |
| --- | ---: | ---: | --- |
| gpt-6.1-sol | 10,000 | 4,000,000 | HTTP 200, `x-ratelimit-limit-*` |
| gpt-6.1-terra | 10,000 | 4,000,000 | HTTP 200, `x-ratelimit-limit-*` |

These are the effective limits reported for the tested models/key, not a
guarantee of independent additive pools, account spend limits, or future capacity.
The sanitized receipts are in
`artifacts/provider-concurrency-20261031/account-limits.json`.
Both DeepSeek models also returned HTTP 200, but exposed no quota headers.
DeepSeek publishes account concurrency defaults of Flash 2,500 / Pro 500;
an account-specific expansion has **not** been verified. Do not label those
defaults as a measurement of this account or discover them by stress testing.

The implementation reuses the existing boundaries:

- Cloudflare's `USER_RATE_LIMIT` admits approximately 60 requests per 60 seconds
  **per authenticated user**, including all model/tool operations. A rejected
  request never reaches the provider and returns `Retry-After: 60`. Its counters
  are approximate and local to a Cloudflare location, not a strict global
  semaphore or a provider-token budget. Users do not share one 60-RPM bucket.
- DeepSeek Responses receives `user` from the verified JWT subject, overriding
  client-supplied identifiers. This uses DeepSeek's native cache and scheduling
  isolation. It does not allocate additional account capacity.
- Upstream `Retry-After`, request IDs, and documented OpenAI rate-limit headers
  survive the Worker. SDK retries remain disabled and AI Gateway uses one
  attempt; there is no additional queue or automatic provider/model rerouting.
- The existing `ProviderRetryPolicy` now lives in the provider-neutral client
  module and is shared by `ModelToolLoop` and direct non-stream calls. It allows
  three attempts total, honors a valid `Retry-After` without truncating it,
  otherwise uses exponential backoff with equal jitter (initial ceiling 1 s,
  maximum 30 s). Explicit quota/billing failures are not retried.
- Streaming replay remains owned by `ModelToolLoop`, including retracting
  provisional output and refusing ambiguous replay after tool calls. OpenAI
  direct/background calls retry only before observing a response event; sleep
  is cancellable. DeepSeek retains per-attempt usage accounting.

This handles transient overload; it cannot promise zero upstream 429s. A strict
global provider admission scheduler would require shared coordination matched
to request/token/concurrent-stream quotas. The current change deliberately
does not add that separate service or substitute per-process counters for it.
No container, external queue, or new runtime dependency is introduced. Ledger
and Agent remain local. Client changes still require an updated desktop runtime;
deploying the Worker alone cannot update already-installed clients.

References:
- https://developers.openai.com/api/docs/guides/rate-limits
- https://api-docs.deepseek.com/quick_start/rate_limit/
- https://api-docs.deepseek.com/api/create-response/
- https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/

## Per-user analytics — 2026-10-31

Deployed and verified Worker version: `b4529eef-34fc-4e1d-8756-8465689c9ec2`.

The active OpenAI and DeepSeek routes now pass through AI Gateway. In the
Cloudflare dashboard, open **AI Gateway → vestry → User Insights / Logs**.
`metadata.user_id` is the verified Supabase JWT subject, matching the auth user
UUID. Client-supplied attribution and gateway-control headers are discarded.
Metadata also records the provider, operation and (for DeepSeek inference)
pricing version. No email address or ledger content is added to metadata.

The Worker requires authenticated gateway access, records metadata-only logs
(`cf-aig-collect-log-payload: false`), skips gateway caching, uses only platform
provider keys, and leaves retries to the existing local adapters. There is no
Unified Billing fallback. The client receives the AI Gateway log/request ID for
correlation. Agent execution and the financial ledger remain local.

### DeepSeek Responses metering

Live probes found that Cloudflare's native `deepseek/responses` path forwarded
responses successfully but reported zero input/output tokens and zero cost.
The official **Custom Provider** route correctly extracts the native Responses
usage, including streamed usage, cached inputs and reasoning tokens. No custom
SSE parser or protocol conversion was added to the Worker.

Pricing comes from `vestry/infrastructure/deepseek_tariffs.json`, shared by the
Python usage reporting and Worker tariff selector. Only this file owns the
tariffs, holidays and UTC peak windows. `cf-aig-custom-cost` delegates cost
arithmetic to Cloudflare. The current official pricing page again lists Pro at
its own tariff; its restoration date is not stated. The shared card preserves
the prior historical rule and applies the newly observed Pro tariff starting
at the verification timestamp `2026-10-31T07:36:33Z`, not an inferred earlier date.

**Verified compatibility adjustment:** Cloudflare's custom-provider cost path
currently treats cached input as additional to `input_tokens`, although native
DeepSeek Responses includes cache reads in that total. Supplying the ordinary
cache price therefore overcounts input cost. The Worker sends a cache credit
equal to `cache_price - input_price`, giving the equivalent formula:

```text
input_total * input_price + cached_input * (cache_price - input_price)
  + output_total * output_price
= uncached_input * input_price + cached_input * cache_price
  + output_total * output_price
```

The negative cache entry is a compatibility credit, not DeepSeek's published
cache tariff. It is accepted by the live Custom Costs API and applies only to
our custom DeepSeek route; do not copy it to Cloudflare's native providers.
Revalidate this contract after Cloudflare changes custom-provider accounting.
Reasoning tokens are already part of output and are not charged a second time.

Tests cover UTC boundaries, holidays, weekends, dated Pro rates, user separation,
spoofed metadata/prices, streaming, cancellation and missing gateway credentials.
Live evidence is in `artifacts/inference-user-insights-20261031/`: initial native
zero-usage evidence, custom-provider cache overcount evidence, and final deployed
acceptance. Temporary auth users are removed after probes. Payload fields in
read-back logs must be empty.

### Limits of these statistics

- Model costs are tariff estimates, not reconciled provider invoices or user
  charges. No subscription, quota reservation, or billing ledger was added.
- DeepSeek Search/Fetch are tracked by user and operation but are per-request
  products, not token-priced inference; AI Gateway's token-cost total does not
  include their standalone request fees.
- TypeSafe is still inactive (no platform key); it is not included in this
  verified analytics coverage.
- Old zero-token logs cannot be repaired by changing the route. The repair
  applies to new requests; raw payloads were intentionally not retained.
- This integration does not establish Hong Kong/mainland connectivity. The
  earlier regional incident still needs acceptance on the user's actual network.

References:
- https://developers.cloudflare.com/ai-gateway/observability/user-insights/
- https://developers.cloudflare.com/ai-gateway/observability/custom-metadata/
- https://developers.cloudflare.com/ai-gateway/observability/logging/
- https://developers.cloudflare.com/ai-gateway/configuration/custom-providers/
- https://developers.cloudflare.com/ai-gateway/configuration/custom-costs/
- https://api-docs.deepseek.com/quick_start/pricing/

## Named user usage and sessions — 2026-11-01

Worker version `1c0522a3-30aa-4a90-9a87-d281e40b7799` accepts
`x-vestry-session-id` and percent-encoded `x-vestry-username` from the managed
Python transport. The transport reads the existing chat usage context and the
signed-in product profile. Chat turns, nested tools and retries share the
durable chat ID; a background workflow without a chat uses its existing run ID.
Changing the product username updates the online display label immediately.

The Worker always derives `user_id` from its verified JWT. `username` is only a
display label, never an authorization field. Metadata now contains `user_id`,
`username`, `session_id`, `operation`, and (for DeepSeek) `pricing_version`.
`provider` is already a native Gateway dimension and no longer consumes a
custom metadata entry. The maximum is still five. Payload logging remains off.

**Dashboard identity selection matters:** in User Insights, change the identity
selector from **Auto — Cloudflare user ID** to the custom metadata key
`user_id` (stable identity) or `username` (readable label). Without Cloudflare
Access the automatic identity dimensions are empty; adding custom metadata
does not change that selector. Selecting `username` was visually confirmed by
the user's screenshot showing the two named test users and their exact totals.
Use `user_id` for stable historical/account aggregation; usernames can change
and are not an authorization key.

The real two-account check used five native DeepSeek Responses calls, including
SSE. Cloudflare's server-side aggregates matched the provider responses:

| Disposable test user | Requests | Input tokens | Output tokens | Estimated USD cost |
| --- | ---: | ---: | ---: | ---: |
| 用量验收甲 | 2 | 75 | 2 | 0.00001245 |
| 用量验收乙 | 3 | 112 | 3 | 0.00001860 |

Each user's names, request count, token counts, cost and custom session-ID set
were checked independently. The grouped totals matched an independent
gateway-total query, with `sampleInterval = 1`. Auth sessions were revoked,
both test users were deleted and their absence read back; temporary credentials
were removed. Evidence: `artifacts/inference-user-sessions-20261101/`.

`scripts/cloudflare_ai_usage.py` provides the same read-only report using
`CLOUDFLARE_API_TOKEN` and explicit custom metadata dimensions. It groups by UUID
and lists observed usernames, so a rename does not silently create a new user.
Use timezone-aware minute-aligned start/end bounds: the request dataset records
minute buckets. It reconciles all per-user totals against the gateway total.

Limits:

- Older requests retain their original `user_id`; those can still be mapped to
  users, but they do not acquire a historical `username` or `session_id`.
- Existing installed clients need the updated Python transport to send the new
  labels. Deploying the Worker alone cannot update their local code. No desktop
  package was built or released in this change.
- The dashboard's native **Sessions** column still showed zero in the user's
  screenshot. Custom session IDs and their one-/two-session grouping were
  verified through the API; the native session-analysis column was not accepted
  as working. No Access login or prompt classification was enabled.
- Previous deployment probes remain in historical analytics even after their
  temporary auth accounts are deleted. Those histories were not deleted.
