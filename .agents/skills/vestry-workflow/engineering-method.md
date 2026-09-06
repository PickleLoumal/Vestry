# Vestry engineering method

Read the sections relevant to the changed boundary. [SKILL.md](SKILL.md) owns
scope, authority, validation proportionality, and communication.

## Evidence and ownership

Read the actual caller, owner, and affected consumers before designing an
interface. Follow persistence, transport, or provider seams when the failure
crosses them. Current tests describe existing expectations; inspect the active
runtime to verify a reported failure. Use official provider/library sources
for external contracts and concrete reference source when parity is requested.

Identify the expected invariant and earliest observed divergence. Use a short
hypothesis table when several plausible owners remain; a simple defect does
not need one. Do not attribute missing data to the model when the projection
already discarded it. Identify actor, ledger, timezone, currency, and date
window when they affect the result, without exposing credentials.

## Local runtime evidence

When the user reports a Vestry UI, browser-console, API, startup, or local-data
problem, assume their active local runtime was launched with `just vestry`
unless they explicitly say they are using the Docker/web-development stack or a
standalone backend. The `just vestry` path is Electron + Vite + the Python
desktop sidecar + embedded PostgreSQL; it is not the `docker compose` + manual
`uvicorn` startup path documented for server/web development.

Build the diagnostic feedback loop against that real desktop runtime:

1. Read `Justfile` and `desktop/scripts/dev.sh` when the launch chain matters.
2. Inspect the Electron sidecar log first. In development its normal location
   is `~/Library/Logs/@vestry/desktop/vestry-backend.log`; if the Electron app
   name or packaging mode differs, resolve the exact log path from
   `desktop/src/main.ts` / Electron's `app.getPath("logs")` rather than guessing.
3. Trace failures through the sidecar's embedded database and desktop data home
   (`~/Library/Application Support/Vestry-Dev` in development) before checking
   Docker services or server-mode DSNs.
4. Correlate the user's failing request path and timestamp with the sidecar
   traceback. Browser console status codes alone are symptoms, not root-cause
   evidence.
5. Do not start a separate `uvicorn`, Docker database, or replacement backend
   and treat its behavior as reproduction of a `just vestry` failure. A
   standalone process is allowed only as a clearly labeled isolated probe after
   the desktop-runtime evidence has been captured; stop it afterward and do not
   let it contend for the sidecar port.

For `just vestry`, an unauthenticated `GET /admin/auth/me` probe may legitimately
return `401` because the admin SPA uses a separate cookie session. Do not group
that expected auth probe with user API `500` responses without traceback
evidence that they share a cause.


## Complete Upgrade, Consolidation, And Stability

Treat “complete fix”, “complete upgrade”, “fully optimize”, and equivalent user
instructions as acceptance requirements. They do not authorize an unbounded
rewrite, but they do rule out a deliberately incomplete “first version” inside
the agreed boundary.

Before implementation, define the bounded completion path:

```text
authoritative input / state
  -> canonical owner and contract
  -> every in-scope execution and persistence path
  -> every live and restored consumer
  -> obsolete path removal
  -> focused regression and realistic replay
```

Preserve these completion invariants:

- Upgrade the existing canonical Module or component system. Do not create a
  parallel registry, engine, schema family, cache, projector, renderer, or
  retry path merely because adding a new path is locally easier.
- Migrate all in-scope consumers in the same slice. Search for the old symbol,
  old contract shape, legacy branch, fallback, and duplicated business rule
  before declaring completion.
- Delete superseded adapters, wrappers, compatibility aliases, and shadow
  implementations once their consumers move. Keep a bridge only for a named
  external contract with an owner, removal condition, and expiry.
- Normalize one vocabulary, state machine, schema, and failure meaning across
  layers. A wrapper that translates between two internal meanings is technical
  debt, not standardization.
- Derive stability from explicit state, single ownership, idempotency, bounded
  concurrency, and observable failures. Do not add catch-all exception paths,
  speculative retries, permissive schema fallbacks, or impossible-state guards
  that hide the first divergent owner.
- Duplicate validation is justified only when distinct trust boundaries need
  the same invariant—for example provider input validation plus a shared
  domain-engine invariant. Both layers must express the same rule; neither may
  silently coerce invalid input into a different meaning.

When an exact reference implementation is part of the task, read its actual
source and state transitions before editing. Reuse the repository's existing
shared primitive where it represents the same contract. Do not approximate the
reference with accumulated CSS/branch patches or describe a look-alike as
one-to-one parity.


## JSON snapshots

Recursive JSON normalization, freeze/thaw, and immutable Mapping inspection
are owned by `vestry.runtime.json_types`. Follow
[chat-runtime.md](chat-runtime.md#frozen-json-checkpoints-and-events) when that
seam changes; shallow `dict(snapshot)` does not thaw nested values.

## Verification and review

Reproduce the failing boundary when possible and check the changed invariant
where it can fail. Add a regression for a reproducible logic/state defect;
reuse existing coverage when sufficient. Replay the same runtime/account path
when required by acceptance and authorized. Inspect returned meaning and state,
not only command exit status. A substantial implementation needs a final review
of its diff for semantic drift, concurrency, persistence, obsolete paths, and
regressions; this does not require a separate agent.

Do not force TDD or a realistic long analysis onto copy, docs, or isolated
presentational work. Complete relevant checks, then stop testing unless new
evidence warrants more. Preserve runtime/visual gaps in the final answer.

For experimental changes to production attribution, verification, or model-tool
protocols, read [research-evidence.md](research-evidence.md). Its experiment
gates do not apply to routine skill editing or already-established bug fixes.
