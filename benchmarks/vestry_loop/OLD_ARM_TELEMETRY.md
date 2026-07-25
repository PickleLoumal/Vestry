# Old-arm tool telemetry overlay

The paired live benchmark needs to distinguish a provider-visible logical tool
call from an actual handler dispatch. Revision
`2808954332c863f26e2659bf3dc83b1d4b0f29ce` records only the canonical durable
journal, so it cannot independently expose repeated physical reads. This
benchmark-only overlay adds that observation without backporting Vestry Loop
deduplication or changing the old journal's decisions.

The instrumented old arm is used only for duplicate/exactly-once accounting.
Primary cost and latency acceptance must run clean, unpatched old and new arms;
the overlay performs awaited audit inserts and would otherwise add observer
latency to only one side of the comparison.

## Behavior boundary

The installer accepts only the exact archived source bytes of the frozen
revision. It verifies that `vestry/runtime/durable_intent.py` has SHA-256
`20a981efb5bd7aa8d4faf4e182d8d4a7f061b39533cf390325ed596f5b719010` and
leaves it byte-for-byte unchanged. Therefore the old arm retains its original:

- tool-call lookup and write-only semantic match;
- read replay and retry rules;
- mutation uncertainty rule;
- canonical completion update;
- provider call IDs, with no single-flight or new coordination policy.

Only `vestry/orchestrator/tool_runtime_handlers.py` is instrumented, and
`vestry/runtime/old_arm_tool_audit.py` is added to the temporary archive. The
observer appends payload-free rows to `rag_intent_tool_execution_attempts` at
these boundaries:

| Old-runtime boundary | Audit stage |
|---|---|
| provider call accepted by the wrapper | `logical_admitted` |
| old journal returns `execute` | `journal_claimed` |
| old journal returns `replay` | `replay` |
| old journal returns `uncertain` | `uncertain` |
| immediately before the raw handler | `physical_started` |
| canonical completion succeeds | `physical_completed` |
| handler task is cancelled | `physical_cancelled` |
| a non-`Exception` handler failure escapes | `physical_failed` |

The module accepts the current schema's `deduplicated` stage for contract
parity, but the old arm never emits it because adding single-flight would be a
behavioral backport rather than observation.

Audit writes are fail-open and never store raw arguments, outputs, prompts,
credentials, or DSNs. The acceptance harness still fails its observability
gate when audit rows are absent or incomplete. The old decision object does
not expose the canonical call ID selected by its write-replay query, so the
overlay records the provider call ID in `journal_call_id`; the paired duplicate
metrics use `attempt_id`, `semantic_key`, stages, and `source_revision`, not
that informational column.

## Prepare the clean old arm

Run this from the Vestry workspace. Use a new temporary directory for every
benchmark suite:

```bash
VESTRY_WORKSPACE="$(pwd)"
OLD_ARM_SOURCE="$(mktemp -d /private/tmp/vestry-loop-old.XXXXXX)"
git archive 2808954332c863f26e2659bf3dc83b1d4b0f29ce \
  | tar -x -C "$OLD_ARM_SOURCE"

source venv/bin/activate
python benchmarks/vestry_loop/install_old_arm_telemetry.py \
  --source-dir "$OLD_ARM_SOURCE"
```

The installer prints a JSON receipt. Freeze these values in the suite evidence:

```text
base_revision     2808954332c863f26e2659bf3dc83b1d4b0f29ce
overlay_sha256    1b4f6a778f6d33652a9b4e110fe7afbf65e5c87838d39531e54f37dc332e8ed7
handler_sha256    9d61b6f6db46a0f5db0ba3c1db81b44f9fa620dbe764b5bb9049836225196ca1
audit_module_sha256
                   4fff9106fb4313f86afc7ab7cb3560c03b00ba35ef4d41ce3eb31963c0f7d4fe
```

`--check-only` validates and compiles the prospective overlay without writing.
Installation is idempotent, but any partial patch, source drift, or modified
overlay is rejected instead of being fuzzily applied.

## Database and server launch

The old runtime's schema bootstrap predates the append-only attempts table.
Apply the migration to both isolated benchmark journal snapshots before making
any provider call:

```bash
psql "$VESTRY_OLD_BENCH_JOURNAL_DSN" -v ON_ERROR_STOP=1 \
  -f supabase/migrations/20260722050000_tool_execution_attempt_audit.sql
psql "$VESTRY_NEW_BENCH_JOURNAL_DSN" -v ON_ERROR_STOP=1 \
  -f supabase/migrations/20260722050000_tool_execution_attempt_audit.sql
```

Never point these commands at a shared or production database. Restore two
identical dedicated snapshots, use separate benchmark users, and export the
same frozen provider/runtime flags for both processes. Start the old server in
its archive so Python cannot resolve the current workspace package first:

```bash
(
  cd "$OLD_ARM_SOURCE"
  PYTHONPATH="$OLD_ARM_SOURCE" \
    "$VESTRY_WORKSPACE/venv/bin/python" -m uvicorn \
    vestry.presentation.app:app --host 127.0.0.1 --port 8001
)
```

Start the new server separately on port `8002`, then run
`live_acceptance.py` as documented in `README.md`. Keep the old arm's
`runtime_sha` equal to the frozen Git SHA. Add the following facts to the
manifest's frozen `controls` object so `run_manifest.json` cryptographically
binds the observation overlay:

```json
{
  "old_arm_tool_audit_overlay": "sha256:1b4f6a778f6d33652a9b4e110fe7afbf65e5c87838d39531e54f37dc332e8ed7",
  "old_arm_durable_intent": "sha256:20a981efb5bd7aa8d4faf4e182d8d4a7f061b39533cf390325ed596f5b719010"
}
```

## Verification

The focused test extracts two independent clean archives, installs the overlay
into only one, executes `execute`, tool-error, `replay`, and `uncertain`
scenarios plus an audit-database outage with fake stores, and compares every
non-telemetry output and journal call. It also verifies the expected stage
sequence and rejects durable-journal drift:

```bash
source venv/bin/activate
pytest -q benchmarks/vestry_loop/test_old_arm_telemetry.py
ruff check \
  benchmarks/vestry_loop/install_old_arm_telemetry.py \
  benchmarks/vestry_loop/old_arm_tool_audit.py \
  benchmarks/vestry_loop/test_old_arm_telemetry.py
```
