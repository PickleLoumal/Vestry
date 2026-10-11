# Vestry engineering method

Read the sections relevant to the changed boundary. [SKILL.md](SKILL.md) owns
scope, authority, validation proportionality, and communication.

## Evidence, ownership, and mature solutions

Read the actual caller, owner, and affected consumers; trace persistence,
transport, and provider seams when the failure crosses them. Establish the
expected invariant and earliest runtime divergence. Tests describe tested
behavior; logs and the active account establish the reported failure. Identify
actor, ledger, timezone, currency, and dates when material. Use a hypothesis
comparison only while competing owners remain plausible.

For nontrivial design or diagnosis, identify whether the mechanism is a known
problem, variant, or combination before inventing a solution. Search by that
mechanism as well as the symptom. Deeply read relevant official documentation,
primary implementation/source, maintained libraries, papers, and issue/community
discussions for assumptions, state transitions, version constraints, and known
failures. Follow useful leads beyond the first result; search snippets, a skill,
or an unopened link do not establish best practice. Community reports locate
candidate mechanisms; verify them against primary sources and the actual code.

Prefer the existing canonical owner and a mature implementation or library over
hand-maintained generic parsing, rendering, synchronization, or calculation.
Explain material fit and differences; if custom work is necessary, identify the
unmet contract and keep the adaptation minimal. A request for one-to-one parity
requires reading the reference source and state transitions. Financial method
selection belongs in [financial-tools.md](financial-tools.md#financial-method-selection).
Depth follows uncertainty and impact; a simple established defect does not need
a research ceremony, source quota, or fixed comparison template.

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

Complete the agreed journey through authoritative input, the canonical owner,
all in-scope execution/persistence paths, and live/restored consumers. “Complete
fix/upgrade/optimization” rules out a deliberately incomplete first version,
without expanding the product boundary.

- Repair the earliest demonstrated divergence. Normalize vocabulary, state,
  schema, calculation, approval, and failure meaning at their shared owner;
  downstream filtering or prompt patches cannot repair missing upstream facts.
- Extend the existing module/component instead of adding a parallel engine,
  registry, schema, cache, projector, renderer, retry path, or business rule.
  A sample exposing a general defect calls for a general fix, not file-, bank-,
  or account-specific rules. Keep genuine external-format adaptation at its
  explicit parser boundary.
- Migrate every in-scope consumer. Search for old symbols, contract shapes,
  branches, fallbacks, and duplicated rules; delete superseded adapters,
  wrappers, aliases, and shadow paths. Retain compatibility only for a named
  external consumer with an owner and removal condition.
- Stability comes from explicit state, single ownership, idempotency, bounded
  concurrency, and observable failure. Remove redundant guards, handshakes,
  retries, and internal compatibility that hide or contradict the contract.
  Keep necessary authorization, accounting, and integrity invariants; validate
  at distinct trust boundaries only when each needs the same invariant.

## JSON snapshots

Recursive JSON normalization, freeze/thaw, and immutable Mapping inspection
are owned by `vestry.runtime.json_types`. Follow
[chat-runtime.md](chat-runtime.md#frozen-json-checkpoints-and-events) when that
seam changes; shallow `dict(snapshot)` does not thaw nested values.

## Verification and review

[SKILL.md](SKILL.md#runtime-and-validation) owns proportional checks. Reproduce
the changed boundary, inspect returned meaning and state, and reuse coverage
or add a regression for a reproducible logic/state defect. Replay the same
runtime/account path when required and authorized. Review substantial changes
for semantic drift, concurrency, persistence, obsolete paths, and regressions.

At a user-defined milestone, repair confirmed failures and revalidate them
before another E2E round or scale increase. Honor “fix then report”, paused
experiments, and necessary-checks-only instructions. Obvious duplicate code can
be removed directly; use controlled ablation when the mechanism is uncertain.
Deleting an implicated old path need not be postponed merely to vary one line
at a time. Model experiments and unproven answer-path changes use
[research-evidence.md](research-evidence.md); its production gates do not apply
to routine skill edits or established bug fixes.
