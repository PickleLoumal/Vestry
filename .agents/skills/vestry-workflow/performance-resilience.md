# Vestry Performance And Resilience

Use this module for startup latency, Chat TTFT, provider behavior, prompt cache,
background enrichment, request duplication, and loading stalls.

## Contents

1. [Measure boundaries before naming a bottleneck](#measure-boundaries-before-naming-a-bottleneck)
2. [Do not default to prompt size](#do-not-default-to-prompt-size)
3. [Prompt cache semantics](#prompt-cache-semantics)
4. [Connection and process warmth](#connection-and-process-warmth)
5. [Local-first data, optional enrichment](#local-first-data-optional-enrichment)
6. [Frontend loading ownership](#frontend-loading-ownership)
7. [Performance changes must preserve behavior](#performance-changes-must-preserve-behavior)
8. [Validation checklist](#validation-checklist)

## Measure Boundaries Before Naming A Bottleneck

Do not infer the bottleneck from total elapsed time. Capture a timeline:

```text
client submit
  -> server admission
  -> memory/skill/context preparation
  -> connection acquisition / DNS / TLS
  -> provider request accepted
  -> first upstream delta
  -> runtime projection
  -> client paint
  -> tool/verification/final completion
```

Record median and tail behavior across warm and cold runs. One slow run does
not establish a provider floor; one fast run does not prove production
resilience.

### Controlled provider benchmark matrix

Vary one factor at a time:

- same connection versus a new client/connection;
- small versus representative prompt/tool schema;
- cached versus uncached prefix;
- output-token limit and reasoning/effort mode;
- target model/profile;
- warm versus cold application process;
- direct provider call versus full Vestry runtime.

Use the Electron-configured provider/account only when authorized and never
print the key. Prefer official provider documentation and primary SDK/source
for request/caching semantics. Community reports are supporting evidence, not
the contract.

## Do Not Default To Prompt Size

A 31k/52k-character request may contribute to latency, but it is not the
default explanation. Demonstrate its effect with controlled measurements.

- Separate schema serialization time from provider prefill/TTFT.
- Compare the same request with and without the suspect context.
- Keep answer quality and required tool/citation contracts intact while
  testing; a faster but semantically crippled request is not a valid win.
- Optimize duplicated or stale context when proven, not merely because the
  number looks large.

## Prompt Cache Semantics

Provider `cached input` normally means prefix-computation reuse, not reuse of a
previous answer.

- The model still generates new reasoning/output after the cached prefix.
- High cached-input counts can accumulate across multiple provider turns.
- Do not blame missing citations, repeated prose, or an outdated conclusion on
  caching without a reproducible provider-level test.
- Keep cacheable stable prefixes stable; keep per-turn evidence and user intent
  outside assumptions that would make them stale.

## Connection And Process Warmth

- Reuse provider HTTP clients and keep-alive connections where supported.
- Warm DNS/TLS/client pools in the background at process startup when safe.
- Do not block app readiness on an optional provider prewarm.
- Capture cold/warm connection timing separately from server-side model TTFT.
- A failed xAI/Gemini/GLM prewarm is evidence of network conditions; it must not
  block local product functionality.

## Local-First Data, Optional Enrichment

Local financial results must not wait indefinitely for optional market or web
enrichment.

```text
request path
  -> local SQL / ledger calculation
  -> immediate useful response

background enrichment owner
  -> bounded external request
  -> validate result
  -> cache/snapshot update
  -> refresh or notify consumer
  -> fallback on timeout/failure
```

`asyncio.to_thread(fn)` followed by `await` only moves blocking work off the
event loop; it still blocks that HTTP response. A real background product task
has an owner, durable or cacheable result, timeout, cancellation behavior, and
a later delivery/refresh path.

### External dependency contract

- Set strict connection and total timeouts.
- Bound retries and apply backoff only to retryable failures.
- Return a typed fallback/availability state; never load forever.
- Cache successful enrichment with explicit freshness.
- Deduplicate identical in-flight work (singleflight) across Toolbar, Overview,
  or other consumers.
- Share one query owner when two components need the same deepscan.
- Do not let external failure erase already available local metrics.
- Log timing/status without credentials or sensitive financial payloads.

Historical drawdown and similar market augmentation are optional enrichment for
the first Overview paint. The initial deepscan returns local financial data;
enrichment updates later or falls back.

## Frontend Loading Ownership

- A query remains loading only while required data is unavailable.
- Optional enrichment has its own status and cannot hold the whole page.
- Preserve the real card/header geometry while required data loads.
- Distinguish loading, stale-with-refresh, unavailable fallback, and terminal
  error.
- Deduplicate component requests at the query/data owner rather than masking
  duplicate spinners.

## Performance Changes Must Preserve Behavior

Before replacing an animation, stream cadence, or renderer:

1. Profile render count, state churn, layout/paint, and main-thread work.
2. Identify the owner of the excess work.
3. Isolate/memoize or reduce event churn first.
4. Preserve the requested path, timing, easing, repetitions, and visual result.
5. Treat a visual rewrite as a product-design change requiring explicit user
   approval.

For Chat run timelines, batch high-frequency upserts at the timeline owner,
collapse only consecutive Thinking items, and feed memoized rows stable
transcript snapshots. Preserve causal ordering, terminal transitions, active
group lifecycle, and explicit user expand/collapse state.

The July 21 citation-animation CSS rewrite was rolled back. Do not cite it as
the current baseline or reapply it automatically.

## Validation Checklist

- [ ] Timings identify network, provider, runtime, reducer, and paint seams.
- [ ] Cold and warm runs are separated.
- [ ] Prompt-size claims come from a controlled comparison.
- [ ] Cache is treated as prefix computation, not stale-answer reuse.
- [ ] First meaningful delta is delivered immediately.
- [ ] Later deltas are bounded/coalesced without ordering loss.
- [ ] Timeline throttling preserves terminal events, group lifecycle, and user
      expansion state.
- [ ] Optional external work has timeout, fallback, cache, and ownership.
- [ ] Identical requests are deduplicated.
- [ ] Local financial data remains available during network failure.
- [ ] Loading/error/fallback UI states terminate correctly.
- [ ] Performance work preserves visual and semantic behavior.
