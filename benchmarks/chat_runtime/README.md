# Long-conversation performance

Run only against an explicitly selected disposable PostgreSQL 16 database:

```sh
source venv/bin/activate
python -m benchmarks.chat_runtime.long_history \
  --dsn "$VESTRY_HISTORY_TEST_DSN" \
  --sizes 100 1000 10000 --samples 7 \
  --output /tmp/long-history.json
```

The benchmark creates and removes its own random schema, seeds synthetic turns,
inputs and protocol records, then runs the production replay and input-receipt
readers. It uses existing materialized history indexes: this measures archive
reading, not first-time legacy backfill. Each turn has 50 protocol records by
default (three retained) and ten accepted inputs. No provider is called and no
existing user data is needed. Only the four synthetic tables are analyzed.

Output includes warm median/min/max call durations, returned record counts and
`EXPLAIN (ANALYZE, BUFFERS)` plans. Samples follow one warmup and query-plan
inspection. Call durations include SQL, transport, Python decoding and thread
handoff; they exclude real WS/browser/provider latency. Explain plans are useful
structural evidence, but their timing is not the application timing and a
seven-sample maximum is not a production percentile. Keep the observed ranges
and operation counts when comparing noisy shared runners.

Regression coverage:

- `tests/test_chat_long_history_postgres.py` uses custom and generic PostgreSQL
  plans to assert that compact replay reads retained payloads without scanning
  old token prefixes, and reconnect keeps every missing raw delta.
- `tests/test_chat_input_identity_index.py` executes the forward migration twice,
  preserves duplicate/null identities and tenant boundaries, and checks the
  receipt lookup plan.
- `ChatTranscriptViewport.test.tsx` checks 20,000-row tail growth, immutable
  published geometry, anchor compensation and width invalidation. These are
  DOM/algorithm tests, not Electron paint measurements.

The implementation retains one protocol projection, one input-admission owner
and one viewport. The receipt index is non-unique so legacy duplicate identities
remain visible to conflict validation. Building that index is a real migration
with storage/write cost; it is not an input cache or permission bypass.
