# Chat history ownership and source comparison

Reviewed against `openai/codex` commit
`b7056f3408522716b6643c8b3e23ce7c9b53b041` on 2026-11-16. The references below
are source inspection, not a claim that Codex was built or benchmarked here.

## State and revision

[ContextManager](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/core/src/context_manager/history.rs#L105)
shares immutable history using `Arc<Vec<ResponseItemEnvelope>>`. Its snapshot
method shares history and copies scalar revisions; it does not encode and decode
the entire transcript to change a revision. History replacement, user input and
review context have different revision meanings. Their number alone does not
make them redundant.

In Vestry, provider turn count measures sampling, the durable frontier index
orders checkpoint writes, and the committed input ordinal records inbox
consumption. Compaction can advance the frontier without sampling; it can remove
the visible text of an already consumed input. These counters must stay
independent. Encoding history solely to change a scalar is unnecessary work.
Checkpoint CAS, input consumption and storage hashing remain distinct contracts.
The frontier index has one persisted owner, `IntentFrontierCheckpoint`. Cold
permission recovery passes that claimed checkpoint's index through the same
loop-resume input as normal recovery. `ResponsesLoopState.updated` validates
typed fields directly, preserving history item objects; wire serialization is
reserved for the persistence boundary.

## Fork and history loading

[Fork preparation](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/thread-store/src/local/paginated_fork.rs#L18)
holds a lifecycle reservation while fixing the source boundary.
[Model context loading](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/thread-store/src/local/model_context.rs#L98)
uses that frozen prefix and the last usable compaction. Preview recovery uses
the same boundary. The
[app-server fork response](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/app-server/src/request_processors/thread_processor.rs#L5907)
loads paginated full turns only when requested.

Vestry owns fork through a repeatable-read transaction, tenant-scoped canonical
turns, protocol records and attachment publication. `excludeTurns` controls
response detail loading before that work starts. Requested full details use a
single protocol read, grouped by turn. This removes the previous per-turn reads
and the read-then-discard path. Preview comes from the first retained committed
input, not a separate full-history read or a second persisted preview field.

Because fork already copies canonical protocol sequences unchanged, it also
copies terminal history indexes with the current projector version when their
terminal record is present in that same copied prefix. Active or obsolete indexes
are not inherited. The existing projector handles missing indexes on demand;
there is no second projector or cache. All copies commit or roll back together.

Codex's referenced JSONL lineage is not copied into Vestry: it would require
different retention, deletion and multi-tenant authorization semantics. Nor does
omitting response details make the underlying fork constant-time: existing
canonical record and attachment copying still scales with retained history.

## Read work and cancellation

Codex's model-context reader runs its scan outside the async executor and checks
the reader's cancellation signal. Vestry uses its existing 256-record page bound
for decoding full protocol and context-marker reads too. The SQL read releases
its connection before decoding; cancellation prevents subsequent batches from
being scheduled. The current batch may finish, so this is bounded cooperative
cancellation, not a claim that cancelling an async waiter kills a thread.

SQL lookup predicates are emitted only for supplied filters, with values still
bound as parameters. The existing marker-kind index then remains usable in a
generic plan. History-index lookup first materializes the set of missing indexes
before examining raw terminal records; otherwise a prepared generic plan can
scan token rows even when every requested turn is already indexed.

The regression tests follow PostgreSQL's
[EXPLAIN EXECUTE guidance](https://www.postgresql.org/docs/16/sql-prepare.html)
and inspect `pg_prepared_statements` counters. They do not infer generic-plan
behavior from `EXPLAIN` of a freshly parameterized query. The SQL boundary uses
[CTE materialization](https://www.postgresql.org/docs/16/queries-with.html#QUERIES-WITH-CTE-MATERIALIZATION),
not an additional persistent index or application cache.

## Verification boundaries

`test_chat_fork_read_work.py` exercises the real request handler with 1,000 turn
headers (zero detail reads with exclusion, one without), and the PostgreSQL
turn-control/projector path for nested forks, cutoffs, obsolete indexes, active
turns, unauthorized access and transaction rollback. Replay must preserve source
payloads and sequences without rebuilding an inherited current index. These are
synthetic tests, not measurements on a user's device or proof of the reported
production event's cause.

The surrounding design also follows the separation of durable inbox, worker
ownership and outbox described in Anthropic's
[Building always-on agents](https://claude.com/resources/articles/building-always-on-agents).
That article is architectural guidance, not an implementation of Vestry's
checkpoint migration, accounting transactions or desktop lifecycle.
