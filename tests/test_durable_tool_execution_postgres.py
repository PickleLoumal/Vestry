"""Real PostgreSQL proof for durable tool execution audit semantics.

Set ``VESTRY_TEST_RAG_POSTGRES_DSN`` to a disposable PostgreSQL
database. The test creates and drops a uniquely named database so it never
touches application rows in the supplied database.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolRuntimeFatalError
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentLeaseLost,
    DurableToolExecutionAttempt,
    IntentFrontierCheckpoint,
    stable_payload_sha256,
)
from vestry.runtime.loop_state import ResponsesLoopState


def _database_dsn(dsn: str, database: str) -> str:
    parsed = urlsplit(dsn)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"/{database}", parsed.query, parsed.fragment)
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_audit_distinguishes_logical_dedupe_replay_and_physical() -> (
    None
):
    admin_dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN", "").strip()
    if not admin_dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for durable audit integration")

    database = f"vestry_tool_audit_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn, timeout=5.0)
    service: RuntimeStore | None = None
    try:
        await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
        isolated_dsn = _database_dsn(admin_dsn, database)
        service = RuntimeStore(
            dsn=isolated_dsn,
        )
        await service.initialize()
        async with service._pool.acquire() as conn:  # type: ignore[union-attr]
            await service._create_table_if_needed(conn)
            migration = (
                Path(__file__).parents[1]
                / "supabase/migrations/20261115000100_unresolved_tool_operations.sql"
            ).read_text()
            await conn.execute(migration)
            await conn.execute(migration)
            assert await conn.fetchval(
                "SELECT to_regclass('idx_intent_tool_execution_unresolved_operation')"
            ) is not None
        service._table_ensured = True

        user_id = "audit-integration-user"
        session_id = "audit-integration-session"
        run_id = "audit-integration-run"
        lease_id = str(uuid.uuid4())
        checkpoint = IntentFrontierCheckpoint(
            phase="admitted",
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            actor=user_id,
            query="验证 GLM 工具恢复只执行一次",
            provider="glm",
            provider_model="glm-5.2",
            runtime_metadata={},
            frontier_index=0,
        )
        checkpoint_payload = checkpoint.model_dump(mode="json", exclude_none=True)
        async with service._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_intent_checkpoints (
                    user_id, session_id, run_id, status, frontier_index,
                    checkpoint, checkpoint_hash, lease_id, lease_expires_at
                )
                VALUES (
                    $1, $2, $3, 'claimed', 0, $4::jsonb, $5,
                    $6::uuid, NOW() + INTERVAL '5 minutes'
                )
                """,
                user_id,
                session_id,
                run_id,
                json.dumps(
                    checkpoint_payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                stable_payload_sha256(checkpoint_payload),
                lease_id,
            )

        physical_calls = 0

        async def ledger_read(_arguments: dict[str, object]) -> dict[str, object]:
            nonlocal physical_calls
            physical_calls += 1
            await asyncio.sleep(0.03)
            return {
                "balance": "125.00",
                "source_revision": "ledger-revision-7",
            }

        tool_def = ToolDef(
            name="ledger_read",
            input_schema={"type": "object", "properties": {}},
            handler=ledger_read,
            description_builder="Read the ledger",
        )
        store = DurableIntentCheckpointStore(memory=service)

        def runtime_handler():
            return build_runtime_tool_handlers(
                custom_tool_handlers={"ledger_read": ledger_read},
                tool_defs=(tool_def,),
                attribution_run=AttributionRun.open(
                    run_id=run_id,
                    session_id=session_id,
                ),
                intent_store=store,
                intent_user_id=user_id,
                intent_session_id=session_id,
                intent_run_id=run_id,
                intent_lease_id=lease_id,
            )["ledger_read"]

        handler = runtime_handler()
        first, second = await asyncio.gather(
            handler({"account_id": "cash"}, call_id="provider-call-a"),
            handler({"account_id": "cash"}, call_id="provider-call-b"),
        )
        assert (
            first.canonical_payload()
            == second.canonical_payload()
            == {
                "balance": "125.00",
                "source_revision": "ledger-revision-7",
            }
        )
        assert physical_calls == 1

        # A fresh runtime wrapper simulates recovery/a new worker: the provider
        # call ID changes, while the canonical journal result is replayed.
        replay = await runtime_handler()(
            {"account_id": "cash"},
            call_id="provider-call-c",
        )
        assert replay == first
        assert physical_calls == 1

        async with service._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT attempt_id, provider_call_id, journal_call_id,
                       related_attempt_id, semantic_key, stage,
                       source_revision, outcome
                FROM rag_intent_tool_execution_attempts
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                ORDER BY created_at, event_id
                """,
                user_id,
                session_id,
                run_id,
            )
            journal_rows = await conn.fetchval(
                """
                SELECT COUNT(*) FROM rag_intent_tool_executions
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                """,
                user_id,
                session_id,
                run_id,
            )

        stages = [str(row["stage"]) for row in rows]
        assert stages.count("logical_admitted") == 3
        assert stages.count("deduplicated") == 1
        assert stages.count("journal_claimed") == 1
        assert stages.count("replay") == 1
        assert stages.count("physical_started") == 1
        assert stages.count("physical_completed") == 1
        assert int(journal_rows) == 1

        logical_calls = {
            str(row["provider_call_id"])
            for row in rows
            if row["stage"] == "logical_admitted"
        }
        assert logical_calls == {
            "provider-call-a",
            "provider-call-b",
            "provider-call-c",
        }
        assert len({str(row["semantic_key"]) for row in rows}) == 1
        completed = next(row for row in rows if row["stage"] == "physical_completed")
        assert completed["source_revision"] == "ledger-revision-7"
        assert completed["outcome"] == "success"
        deduplicated = next(row for row in rows if row["stage"] == "deduplicated")
        assert deduplicated["related_attempt_id"] is not None

        # A failed receipt stays replayable under its original call ID. A new
        # call can physically retry a read with identical semantic identity.
        transient = True

        async def sometimes_unavailable(_arguments):
            nonlocal transient
            if transient:
                transient = False
                raise TimeoutError
            return {"available": True}

        from dataclasses import replace

        def recovering_read():
            definition = replace(
                tool_def, name="recovering_read", handler=sometimes_unavailable
            )
            return build_runtime_tool_handlers(
                custom_tool_handlers={definition.name: definition.handler},
                tool_defs=(definition,),
                attribution_run=AttributionRun.open(
                    run_id=run_id, session_id=session_id
                ),
                intent_store=store,
                intent_user_id=user_id,
                intent_session_id=session_id,
                intent_run_id=run_id,
                intent_lease_id=lease_id,
            )[definition.name]

        read = recovering_read()
        rejected = await read({}, call_id="failed-read")
        assert not rejected.succeeded
        assert (await read({}, call_id="new-read")).succeeded
        assert (await read({}, call_id="failed-read")).error_code == rejected.error_code
        assert (
            await recovering_read()({}, call_id="failed-read")
        ).error_code == rejected.error_code
        assert (await recovering_read()({}, call_id="replay-new-read")).succeeded

        # A completed journal receipt can still have an unknown physical outcome.
        # Its operation barrier survives a fresh wrapper and a new provider turn,
        # while distinct writes and known-success repeats continue normally.
        remote_commits = 0

        async def remote_write(arguments):
            nonlocal remote_commits
            remote_commits += 1
            if arguments["record"] == "unknown":
                return ToolOutcome.execution_uncertain(tool_name="remote_write")
            return {"record": arguments["record"]}

        remote_def = ToolDef(
            name="remote_write",
            input_schema={
                "type": "object",
                "properties": {"record": {"type": "string"}},
                "required": ["record"],
                "additionalProperties": False,
            },
            handler=remote_write,
            runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        )
        for turn, record in enumerate(("unknown", "unknown", "known", "known")):
            wrapped = build_runtime_tool_handlers(
                custom_tool_handlers={remote_def.name: remote_write},
                tool_defs=(remote_def,),
                attribution_run=AttributionRun.open(
                    run_id=run_id, session_id=session_id
                ),
                intent_store=DurableIntentCheckpointStore(memory=service),
                intent_user_id=user_id,
                intent_session_id=session_id,
                intent_run_id=run_id,
                intent_lease_id=lease_id,
            )[remote_def.name]
            result = await wrapped(
                {"record": record},
                call_id=f"remote-write-{turn}",
                _provider_turn=turn,
            )
            if record == "unknown":
                assert result.response_action.value == "reconcile"
                assert remote_commits == 1
            else:
                assert result.succeeded
                assert remote_commits == turn

        # Preparation can fail after admission but before a physical operation.
        # The durable receipt must say not_started, never leave executing behind.
        def broken_preparation(_arguments, _context):
            raise KeyError("missing canonical field")

        broken_def = ToolDef(
            name="broken_preparation",
            input_schema={"type": "object", "properties": {}},
            handler=ledger_read,
            runtime=ToolRuntimeSpec(prepare_arguments=broken_preparation),
        )
        broken_handler = build_runtime_tool_handlers(
            custom_tool_handlers={broken_def.name: ledger_read},
            tool_defs=(broken_def,),
            attribution_run=AttributionRun.open(run_id=run_id, session_id=session_id),
            intent_store=store,
            intent_user_id=user_id,
            intent_session_id=session_id,
            intent_run_id=run_id,
            intent_lease_id=lease_id,
        )[broken_def.name]
        with pytest.raises(ToolRuntimeFatalError, match="argument preparation"):
            await broken_handler({}, call_id="broken-preparation-call")
        async with service._connection() as conn:
            receipt = await conn.fetchrow(
                "SELECT status, output FROM rag_intent_tool_executions "
                "WHERE call_id=$1",
                "broken-preparation-call",
            )
            started = await conn.fetchval(
                "SELECT count(*) FROM rag_intent_tool_execution_attempts "
                "WHERE provider_call_id=$1 "
                "AND stage IN ('physical_started', 'physical_completed')",
                "broken-preparation-call",
            )
        assert receipt["status"] == "completed"
        outcome = ToolOutcome.from_durable_payload(json.loads(receipt["output"]))
        assert outcome.execution_state.value == "not_started"
        assert outcome.side_effect_state.value == "none"
        assert started == 0

        # Stop is observable while work is running, including default-block
        # reads. Execution receipts retain ownership of side-effect outcomes.
        for mode, behavior in (
            (ExecutionMode.READ, "block"),
            (ExecutionMode.EXTERNAL_WRITE, "block"),
            (ExecutionMode.WORKSPACE_WRITE, "cancel"),
            (ExecutionMode.WORKSPACE_WRITE, "block"),
        ):
            entered = asyncio.Event()
            released = asyncio.Event()

            async def pending_operation(_arguments, entered=entered, released=released):
                entered.set()
                await released.wait()
                return {"finished": True}

            pending_def = ToolDef(
                name=f"pending_{mode.value}_{behavior}",
                input_schema={"type": "object", "properties": {}},
                handler=pending_operation,
                runtime=ToolRuntimeSpec(execution_mode=mode),
                semantics=ToolSemanticsSpec(interrupt_behavior=behavior),
            )
            pending_handler = build_runtime_tool_handlers(
                custom_tool_handlers={pending_def.name: pending_operation},
                tool_defs=(pending_def,),
                attribution_run=AttributionRun.open(
                    run_id=run_id, session_id=session_id
                ),
                intent_store=store,
                intent_user_id=user_id,
                intent_session_id=session_id,
                intent_run_id=run_id,
                intent_lease_id=lease_id,
            )[pending_def.name]
            task = asyncio.create_task(
                pending_handler({}, call_id=f"pending-{mode.value}-{behavior}")
            )
            try:
                await asyncio.wait_for(entered.wait(), 5)
                await store.request_cancellation(
                    user_id=user_id, session_id=session_id, run_id=run_id
                )
                assert await store.cancellation_requested(
                    user_id=user_id,
                    session_id=session_id,
                    run_id=run_id,
                    lease_id=lease_id,
                )
                assert not task.done()
                released.set()
                await asyncio.wait_for(task, 5)
                assert await store.cancellation_requested(
                    user_id=user_id,
                    session_id=session_id,
                    run_id=run_id,
                    lease_id=lease_id,
                )
            finally:
                released.set()
                await asyncio.gather(task, return_exceptions=True)
                async with service._connection() as conn:
                    await conn.execute(
                        "UPDATE rag_intent_checkpoints SET cancel_requested_at=NULL "
                        "WHERE run_id=$1",
                        run_id,
                    )

        # Simulate the old worker crossing the physical-write boundary and
        # disappearing before it can commit the journal result.
        write_arguments = {"amount": "25.00", "currency": "HKD"}
        old_write_attempt = DurableToolExecutionAttempt.create(
            provider_call_id="provider-write-old",
            provider_turn=0,
            tool_name="ledger_write",
            arguments=write_arguments,
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
        )
        assert await store.admit_tool_execution_attempt(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
            attempt=old_write_attempt,
        )
        write_decision = await store.begin_tool_execution(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
            attempt=old_write_attempt,
        )
        assert write_decision.action == "execute"
        await store.record_tool_execution_stage(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
            attempt=old_write_attempt,
            stage="physical_started",
            journal_call_id=write_decision.journal_call_id,
        )

        # A resolved permission frontier is allowed to fence an otherwise
        # healthy old intent lease. Both rows atomically converge on one new
        # lease before any detached handler can run.
        continuation_call_id = "permission-write"
        continuation_lease_id = str(uuid.uuid4())
        async with service._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_tool_continuations (
                    user_id, session_id, call_id, run_id, status, snapshot,
                    lease_id, lease_expires_at
                )
                VALUES (
                    $1, $2, $3, $4, 'claimed', $6::jsonb,
                    $5::uuid, NOW() + INTERVAL '5 minutes'
                )
                """,
                user_id,
                session_id,
                continuation_call_id,
                run_id,
                continuation_lease_id,
                json.dumps(
                    {"loop_state": ResponsesLoopState.create().model_dump(mode="json")}
                ),
            )

        takeover = await store.claim_for_tool_continuation(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            call_id=continuation_call_id,
            continuation_lease_id=continuation_lease_id,
        )
        assert takeover is not None
        assert takeover.lease_id == continuation_lease_id
        assert takeover.checkpoint.provider == "glm"
        assert not await store.owns_lease(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
        )
        assert await store.owns_lease(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=continuation_lease_id,
        )
        assert await store.renew_for_tool_continuation(
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            call_id=continuation_call_id,
            lease_id=continuation_lease_id,
        )

        with pytest.raises(DurableIntentLeaseLost):
            await store.complete_tool_execution(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
                attempt=old_write_attempt,
                journal_call_id=write_decision.journal_call_id,
                output={"transaction_id": "must-not-commit"},
                source_revision=None,
                outcome="success",
            )

        physical_writes = 0

        async def ledger_write(_arguments: dict[str, object]) -> dict[str, object]:
            nonlocal physical_writes
            physical_writes += 1
            return {"transaction_id": "duplicate"}

        write_tool_def = ToolDef(
            name="ledger_write",
            input_schema={"type": "object", "properties": {}},
            handler=ledger_write,
            description_builder="Write one ledger transaction",
            runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
            semantics=ToolSemanticsSpec(
                requires_user_interaction=True,
            ),
            catalog=ToolCatalogSpec(
                permission_class="write",
                resource_claims=(ResourceClaim("ledger", "*", "write"),),
            ),
        )
        recovered_write = build_runtime_tool_handlers(
            custom_tool_handlers={"ledger_write": ledger_write},
            tool_defs=(write_tool_def,),
            attribution_run=AttributionRun.open(
                run_id=run_id,
                session_id=session_id,
            ),
            intent_store=store,
            intent_user_id=user_id,
            intent_session_id=session_id,
            intent_run_id=run_id,
            intent_lease_id=continuation_lease_id,
        )["ledger_write"]
        uncertain_outcome = await recovered_write(
            write_arguments,
            call_id="provider-write-after-takeover",
            _provider_turn=1,
        )
        uncertain = uncertain_outcome.public_payload()
        assert uncertain_outcome.execution_state.value == "uncertain"
        assert uncertain["kind"] == "tool_error"
        assert uncertain["error_code"] == "tool_side_effect_requires_reconciliation"
        assert physical_writes == 0

        wrong_lease = str(uuid.uuid4())
        assert (
            await store.claim_for_tool_continuation(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                call_id=continuation_call_id,
                continuation_lease_id=wrong_lease,
            )
            is None
        )
        async with service._connection() as conn:
            paired_lease = await conn.fetchrow(
                """
                SELECT checkpoint.lease_id AS intent_lease_id,
                       continuation.lease_id AS continuation_lease_id,
                       checkpoint.lease_expires_at > NOW() AS intent_live,
                       continuation.lease_expires_at > NOW() AS continuation_live
                FROM rag_intent_checkpoints checkpoint
                JOIN rag_tool_continuations continuation
                  ON continuation.user_id = checkpoint.user_id
                 AND continuation.session_id = checkpoint.session_id
                 AND continuation.run_id = checkpoint.run_id
                WHERE checkpoint.user_id = $1
                  AND checkpoint.session_id = $2
                  AND checkpoint.run_id = $3
                  AND continuation.call_id = $4
                """,
                user_id,
                session_id,
                run_id,
                continuation_call_id,
            )
            write_stages = await conn.fetch(
                """
                SELECT provider_call_id, stage
                FROM rag_intent_tool_execution_attempts
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND tool_name = 'ledger_write'
                ORDER BY created_at, event_id
                """,
                user_id,
                session_id,
                run_id,
            )
        assert paired_lease is not None
        assert str(paired_lease["intent_lease_id"]) == continuation_lease_id
        assert str(paired_lease["continuation_lease_id"]) == continuation_lease_id
        assert paired_lease["intent_live"] is True
        assert paired_lease["continuation_live"] is True
        assert [(row["provider_call_id"], row["stage"]) for row in write_stages] == [
            ("provider-write-old", "logical_admitted"),
            ("provider-write-old", "journal_claimed"),
            ("provider-write-old", "physical_started"),
            ("provider-write-after-takeover", "logical_admitted"),
            ("provider-write-after-takeover", "uncertain"),
        ]
    finally:
        if service is not None:
            await service.close()
        await admin.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = $1 AND pid <> pg_backend_pid()
            """,
            database,
        )
        await admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
        await admin.close()
