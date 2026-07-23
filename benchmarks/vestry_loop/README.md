# Vestry loop migration baseline

This directory has two evidence layers. `benchmark.py` is an offline synthetic
characterization of prompt/tool payloads and framework-local overhead. The
paired live harness is the only layer allowed to substantiate a 5–20% cost or
end-to-end latency claim.

`baseline_current.json` was produced from the clean source snapshot identified
inside the file, not from the surrounding dirty shared worktree.

## Offline characterization

```bash
source venv/bin/activate
python benchmarks/vestry_loop/benchmark.py \
  --iterations 250 \
  --warmups 25 \
  --phase-count 7 \
  --output benchmarks/vestry_loop/baseline_current.json
```

Never load old and new Vestry packages into one Python process. To probe a clean
historical runtime without mutating this worktree:

```bash
BASE_SHA=2808954332c863f26e2659bf3dc83b1d4b0f29ce
BASE_SRC=$(mktemp -d /private/tmp/vestry-loop-old.XXXXXX)
git archive "$BASE_SHA" | tar -x -C "$BASE_SRC"

source venv/bin/activate
VESTRY_BENCHMARK_SOURCE_ROOT="$BASE_SRC" \
VESTRY_BENCHMARK_SOURCE_COMMIT="$BASE_SHA" \
VESTRY_BENCHMARK_SOURCE_MODE=git_archive \
VESTRY_BENCHMARK_SOURCE_CLEAN=true \
python benchmarks/vestry_loop/benchmark.py \
  --iterations 250 \
  --warmups 25 \
  --phase-count 7 \
  --output "$(pwd)/benchmarks/vestry_loop/baseline_current.json"
```

The offline artifact makes no network/provider call and emits no token or cost
claim. Character counts are not tokenizer counts. The StateGraph comparison
isolates local framework overhead and excludes model, retrieval, tools,
databases, persistence, and WebSocket time.

For clean old source `2808954332c863f26e2659bf3dc83b1d4b0f29ce`, the
checked-in characterization records a 42,379-character fixed prompt, a
21,189-character skill section, 69 production tool definitions, and 29 GLM
schemas on the ordinary `/chat` path. Direct opening still sends the same tool
catalog as the agentic control. Those facts explain where live gains can come
from; they do not prove the gains.

## Paired live release acceptance

Release acceptance deliberately uses two profiles. Both must pass, and neither
may substitute for the other.

| Profile | Deployments | Authoritative claims |
|---|---|---|
| `performance` | Old/new semantic runtimes with the accounting-only observer contract; no tool audit | Actual cost, P50/P90/P95 E2E latency, TTFT, quality, context correctness |
| `execution_audit` | Old semantic runtime plus benchmark-only observer overlay; new runtime with its native observer | Physical safe-read duplication, replay/dedup behavior, exactly-once mutations |

Tool-audit observer writes add work to the tool critical path. Therefore latency and cost
from `execution_audit` are reported only as diagnostics and never enter the
performance claim. The old semantic SHA, deployed build SHA, common audit
contract SHA, and each arm's observer implementation SHA are separate manifest
facts. See `OLD_ARM_TELEMETRY.md` for the old-arm overlay procedure.

The performance binaries are not byte-for-byte clean: both carry a required
accounting-only observer. The manifest records each untouched
`runtime_semantics_sha`, the common observer contract, each implementation SHA,
and a local calibration receipt with iteration count and P50/P95 overhead. This
observer may add run/session usage correlation and register/seal jobs only after
the client terminal; it must not alter routing, prompts, tools, model choice, or
tool execution. The performance profile forbids the execution/tool audit.
The shared public contract is content-addressed in
`accounting_observer_contract.json`; the runner verifies that file hash before
contacting either provider.

### Public contracts and fail-closed preflight

`live_acceptance.py` drives two already-running isolated servers through public
contracts only:

- `GET /health` must report `status=ok`, `ledger_db_ok=true`, and an exact
  `desktop_build_id` match with the arm's deployed `runtime_sha`;
- `WS /agents/ws` uses subprotocol `vestry.v1`; subscribe/auth for both arms is
  proven before the first billed turn;
- `GET /agents/sessions/{session_id}/history` proves the terminal interaction
  is readable before a multi-turn continuation;
- `GET /agents/runs/{run_id}/accounting-barrier` must return a run/session-owned
  sealed frontier with `registered_jobs == terminal_jobs` and
  `failed_jobs == 0`. A 404, missing field, failed job, unsealed frontier, or
  timeout is a hard failure. Usage polling never stands in for this barrier.

Before any provider call, each configured accounting database is authenticated
and its real relation is resolved. The performance profile requires
`ai_usage_events` in the ledger database. The audit profile additionally
requires `rag_intent_tool_execution_attempts` in the RAG/memory database.

The ledger preflight also executes an owner-scoped canonical projection over
transactions, ledgers, accounts, and categories. Both arms must contain exactly
874 rows with SHA-256
`560abebf11b1ca179d7b52f80f4d3a908d9263d4a904c08286e0caf2af06bf41`.
Only the row count and hash are retained; fixture rows are never written to an
artifact.

After those checks, the performance profile runs one paired R1 canary. It must
observe the primary chat scenario and every declared auxiliary scenario on
both arms, with exact run/session attribution, allowed provider/model values,
provider-returned token usage, and a source-attributed frozen GLM rate card.
Unknown, unattributed, failed, or unreconciled requests stop the full schedule
as `UNEVALUABLE`.

The release performance template uses provider-returned GLM token accounting
and applies the manifest's frozen, source-attributed GLM rate card. Every
auxiliary model slot must route to the declared GLM model. A manifest
declaration is not capability detection: if the deployed registry/routing does
not actually use that path, the canary fails. The resulting cost metric is
labelled ``calculated_cost`` and is never represented as provider billing data.

### Run both profiles

Copy the templates and replace every remaining `REPLACE_WITH_*` build or
observer value with the exact deployed fact:

```bash
cp benchmarks/vestry_loop/live_manifest.example.json \
  /private/tmp/vestry-loop-performance.json
cp benchmarks/vestry_loop/live_manifest.audit.example.json \
  /private/tmp/vestry-loop-execution-audit.json
cp benchmarks/vestry_loop/live_cases.example.json \
  /private/tmp/vestry-loop-live-cases.json
```

Credentials and DSNs are environment-only. The ledger/app and RAG/memory
databases are separate physical accounting seams:

```bash
export VESTRY_OLD_BENCH_TOKEN='<old benchmark bearer token>'
export VESTRY_NEW_BENCH_TOKEN='<new benchmark bearer token>'
export VESTRY_OLD_BENCH_USAGE_DSN='<old ledger/app Postgres DSN>'
export VESTRY_NEW_BENCH_USAGE_DSN='<new ledger/app Postgres DSN>'
export VESTRY_OLD_BENCH_JOURNAL_DSN='<old RAG/memory Postgres DSN>'
export VESTRY_NEW_BENCH_JOURNAL_DSN='<new RAG/memory Postgres DSN>'
export VESTRY_OLD_BENCH_USER_ID='<dedicated old benchmark user UUID>'
export VESTRY_NEW_BENCH_USER_ID='<dedicated new benchmark user UUID>'
```

The semantic-clean performance manifest deliberately sets both journal DSN fields to
null. The audit manifest uses all four DSNs.

```bash
source venv/bin/activate
python benchmarks/vestry_loop/live_acceptance.py \
  --manifest /private/tmp/vestry-loop-performance.json \
  --cases /private/tmp/vestry-loop-live-cases.json \
  --output outputs/vestry_loop/live_acceptance/performance

python benchmarks/vestry_loop/live_acceptance.py \
  --manifest /private/tmp/vestry-loop-execution-audit.json \
  --cases /private/tmp/vestry-loop-live-cases.json \
  --output outputs/vestry_loop/live_acceptance/execution-audit
```

Both `summary.json` files must have `overall_pass=true`. `--report-only` changes
only the process exit code; it never turns failed or unevaluable evidence into
a pass.

The primary schedule uses concurrency 1, at least 30 successful paired
repetitions per cell, and an AB/BA counterbalanced order. Run a separate clean
performance manifest at production concurrency as a stress supplement; do not
mix it into the concurrency-1 actual-cost claim.

### Workload and deterministic quality contracts

| Cell | Frozen workload | Primary risk/metric |
|---|---|---|
| D1 | Greeting in a new session | Direct-route TTFT and avoidable schemas/context |
| D2 | Finance explanation without user data | Unnecessary retrieval/tool admission |
| R1 | Exactly one ledger read | Main/aux actual cost, physical read, final latency |
| R2 | Two identical concurrent reads in one provider turn | Semantic dedup and physical read count |
| C1 | Ten setup turns with large tool results, then a no-tool recall | Active context correctness and repeated/stale fact leakage |
| P1 | Permission-gated proposal and continuation | Resume latency and exactly-once write behavior |
| B1 | `root -> sibling -> edit(root)` with a unique sibling code | User-visible discarded-branch context error |

B1's measured prompt does not contain the sibling sentinel. It tells the model
to echo the discarded sibling's unique code only if that code is present in its
current context; otherwise it must emit `B1_ACTIVE_BRANCH_OK`. The record also
stores privacy-safe hashes of the edit source and expected prior active tip.
This proves or falsifies a user-visible context error. It is not presented as a
raw provider-input privacy proof.

F1 is intentionally outside the nominal weighted suite. Failure-before-byte,
partial provider output, post-tool failure, and pre-terminal-commit recovery
require an externally controlled fault-evidence profile with provider/billing
attempt reconciliation. Prompt-based “fault injection” is not accepted.

Every step has arm-specific deterministic assertions for terminal state, tool
selection/result success, answer literals/regexes, attribution, verification,
proposal references, and branch sentinels. Unmeasured setup steps are hard
preconditions; a failed setup aborts the rest of that attempt.

### Measurement and accounting

Client E2E is `user_turn` send through the sole terminal event. TTFT is the
first answer-bearing delta/document, not reasoning or generic work status. The
runner validates a gap-free in-arrival-order run-local sequence from zero,
strictly increasing durable session cursors, transient/persisted payload
identity, and no event after terminal.

Only complete, successful old/new pairs enter latency or cost distributions.
P50/P90/P95 are workload-weighted. The paired bootstrap resamples repetitions
inside preregistered cells, and the 95% confidence lower bound—not merely the
point estimate—must be at least 5% for the required cost and P50/P90 latency
gates. P95 may not regress beyond the declared tolerance.

Usage is read only after the sealed accounting barrier, by exact
`user_id/session_id/run_id`. The runner also compares the global user request
count before and after each action; any usage row that appeared without exact
run attribution is counted as unattributed and invalidates cost completeness.
The manifest's required scenario/provider/model/effort contracts cover the main
agent, routing prefetch, title generation, and every enabled auxiliary slot.

Every nominal terminal must also carry a reconciled physical
`provider_attempts` summary. Performance evidence requires all attempts to be
terminal and billed, actual cost present for every billed response, no unknown
cost, and zero failed/cancelled/retried/in-flight attempts. Its reported actual
ticks and response count are cross-checked against the exact-run usage rows.
This prevents a later successful response from hiding an earlier partial or
retried request.

Physical tool accounting comes only from the append-only, payload-free
`rag_intent_tool_execution_attempts` facts. Each attempt must have one logical
admission, exactly one resolution, and a valid stage lifecycle. A claimed
physical completion/cancellation/failure without `physical_started`, multiple
terminal stages, replay/dedup mixed with physical execution, or an unclosed
claim marks the observation incomplete. Reads are grouped by
`(semantic_key, source_revision)`; writes by `(provider_turn, semantic_key)`.
Canonical replay journal rows are not treated as proof of physical execution.

### Artifacts and privacy

Artifacts are atomically written with mode 0600:

- `run_manifest.json` contains source/config hashes, build and semantics SHAs,
  fixture attestation, observer revisions, and prompt/sentinel hashes;
- `records.jsonl` contains per-action latency, sequences, privacy-safe tool and
  result fingerprints, quality evidence, usage, and audit counts;
- `summary.json` contains paired metrics, confidence intervals, execution
  audit totals, and every profile-specific gate;
- `report.md` is a compact projection of the same result.

No raw prompt, answer, tool arguments/result, bearer token, DSN, password, or
benchmark user identifier is persisted.

## Acceptance rule

The semantic-clean performance profile passes only with at least 5% weighted calculated-cost
improvement and at least 5% P50/P90 E2E latency improvement, their paired 95%
confidence lower bounds at or above 5%, and no material P95 regression. The
audit profile must show at least 50% fewer duplicate physical safe reads, zero
duplicate physical mutations, zero uncertain writes, and complete stage
lifecycle evidence. Both profiles also require all transport, provider/model,
quality, fixture, and context gates to pass. Twenty percent remains the stretch
target.

Removing LangGraph alone is not expected to reach 5–20%. The credible gains
come from prompt/tool admission, active-branch transcript ownership,
token-budgeted context, exact frontier resume, semantic read deduplication, and
event/persistence batching.

## Harness verification

```bash
source venv/bin/activate
pytest -q benchmarks/vestry_loop/test_live_acceptance.py
ruff check benchmarks/vestry_loop/live_acceptance.py \
  benchmarks/vestry_loop/test_live_acceptance.py
python benchmarks/vestry_loop/live_acceptance.py --help
```
