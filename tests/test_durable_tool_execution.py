from __future__ import annotations

import asyncio
import json
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

import pytest

from vestry.orchestrator.tool_contract import ExecutionMode
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableToolExecutionAttempt,
    DurableToolExecutionDecision,
    stable_payload_sha256,
)


class _NoopTransaction(AbstractAsyncContextManager[None]):
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _ConnectionContext(AbstractAsyncContextManager["_ToolJournalConnection"]):
    def __init__(self, connection: _ToolJournalConnection) -> None:
        self._connection = connection

    async def __aenter__(self) -> _ToolJournalConnection:
        return self._connection

    async def __aexit__(self, *_args: object) -> None:
        return None


class _ToolJournalConnection:
    def __init__(self, *, active_lease: str) -> None:
        self.active_lease = active_lease
        self.rows: dict[str, dict[str, Any]] = {}
        self.audit_rows: list[dict[str, Any]] = []

    def transaction(self) -> _NoopTransaction:
        return _NoopTransaction()

    async def fetchval(self, sql: str, *args: Any) -> bool:
        assert "FROM rag_intent_checkpoints" in sql
        return str(args[3]) == self.active_lease

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        assert "FROM rag_intent_tool_executions" in sql
        call_id = str(args[3])
        tool_name = str(args[4])
        semantic_key = str(args[5])
        arguments_hash = str(args[6])

        def requires_reconciliation(row: dict[str, Any]) -> bool:
            return row["execution_mode"] != "read" and (
                row["status"] in {"executing", "uncertain"}
                or (row.get("output") or {}).get("side_effect_state") == "uncertain"
            )

        exact = self.rows.get(call_id)
        if exact is not None:
            return dict(exact)
        matches = [
            row
            for row in self.rows.values()
            if row["tool_name"] == tool_name
            and (
                row["semantic_key"] == semantic_key
                or (
                    row["arguments_hash"] == arguments_hash
                    and requires_reconciliation(row)
                )
            )
        ]
        if not matches:
            return None
        matches.sort(
            key=lambda row: (
                row["semantic_key"] != semantic_key,
                row["status"] != "completed",
                row["call_id"],
            )
        )
        return dict(matches[0])

    async def execute(self, sql: str, *args: Any) -> str:
        if "INSERT INTO rag_intent_tool_execution_attempts" in sql:
            audit = {
                "attempt_id": str(args[3]),
                "provider_call_id": str(args[4]),
                "journal_call_id": args[5],
                "related_attempt_id": args[6],
                "lease_id": str(args[7]),
                "provider_turn": int(args[8]),
                "tool_name": str(args[9]),
                "arguments_hash": str(args[10]),
                "semantic_key": str(args[11]),
                "execution_mode": str(args[12]),
                "stage": str(args[13]),
                "source_revision": args[14],
                "outcome": args[15],
            }
            if any(
                row["attempt_id"] == audit["attempt_id"]
                and row["stage"] == audit["stage"]
                for row in self.audit_rows
            ):
                return "INSERT 0 0"
            self.audit_rows.append(audit)
            return "INSERT 0 1"
        if "INSERT INTO rag_intent_tool_executions" in sql:
            call_id = str(args[3])
            self.rows[call_id] = {
                "call_id": call_id,
                "tool_name": str(args[4]),
                "provider_turn": int(args[5]),
                "arguments_hash": str(args[6]),
                "semantic_key": str(args[7]),
                "execution_mode": str(args[8]),
                "status": "executing",
                "lease_id": str(args[9]),
                "output": None,
            }
            return "INSERT 0 1"
        call_id = str(args[3])
        row = self.rows[call_id]
        if "SET status = 'executing'" in sql:
            row["status"] = "executing"
            row["lease_id"] = str(args[4])
            return "UPDATE 1"
        if "SET status = 'uncertain'" in sql:
            if row["status"] != "completed":
                row["status"] = "uncertain"
            return "UPDATE 1"
        if "SET status = 'completed'" in sql:
            if (
                row["status"] == "executing"
                and row["lease_id"] == str(args[4])
                and str(args[4]) == self.active_lease
            ):
                row["status"] = "completed"
                row["output"] = json.loads(str(args[5]))
                return "UPDATE 1"
            return "UPDATE 0"
        raise AssertionError(f"Unexpected SQL: {sql}")


class _ToolJournalMemory:
    def __init__(self, connection: _ToolJournalConnection) -> None:
        self.connection = connection

    def _connection(self) -> _ConnectionContext:
        return _ConnectionContext(self.connection)

    @staticmethod
    def _parse_jsonb(value: Any) -> Any:
        return json.loads(value) if isinstance(value, str) else value


class _ConcurrentInsertConnection(_ToolJournalConnection):
    """Expose a row that committed after the initial SELECT missed it."""

    def __init__(self, *, active_lease: str) -> None:
        super().__init__(active_lease=active_lease)
        self.inject_conflict = True

    async def execute(self, sql: str, *args: Any) -> str:
        if self.inject_conflict and "INSERT INTO rag_intent_tool_executions" in sql:
            self.inject_conflict = False
            call_id = str(args[3])
            self.rows[call_id] = {
                "call_id": call_id,
                "tool_name": str(args[4]),
                "provider_turn": int(args[5]),
                "arguments_hash": str(args[6]),
                "semantic_key": str(args[7]),
                "execution_mode": str(args[8]),
                "status": "completed",
                "lease_id": str(args[9]),
                "output": {"transaction_id": "tx-concurrent"},
            }
            return "INSERT 0 0"
        return await super().execute(sql, *args)


def _journal_row(
    *,
    call_id: str,
    tool_name: str,
    provider_turn: int,
    arguments: dict[str, Any],
    execution_mode: ExecutionMode,
    status: str,
    lease_id: str,
    output: Any = None,
    logical_identity: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    arguments_hash = stable_payload_sha256(arguments)
    if logical_identity is not None:
        semantic_key = f"{tool_name}:logical:{stable_payload_sha256(logical_identity)}"
    elif execution_mode is ExecutionMode.WORKSPACE_WRITE:
        semantic_key = f"{tool_name}:call:{call_id}"
    else:
        semantic_key = f"{tool_name}:turn:{provider_turn}:arguments:{arguments_hash}"
    return {
        "call_id": call_id,
        "tool_name": tool_name,
        "provider_turn": provider_turn,
        "arguments_hash": arguments_hash,
        "semantic_key": semantic_key,
        "execution_mode": execution_mode.value,
        "status": status,
        "lease_id": lease_id,
        "output": output,
    }


def _store(
    *, active_lease: str
) -> tuple[DurableIntentCheckpointStore, _ToolJournalConnection]:
    connection = _ToolJournalConnection(active_lease=active_lease)
    return (
        DurableIntentCheckpointStore(memory=_ToolJournalMemory(connection)),
        connection,
    )


def _attempt(
    *,
    call_id: str,
    provider_turn: int,
    tool_name: str,
    arguments: dict[str, Any],
    execution_mode: ExecutionMode,
    logical_identity: str | dict[str, Any] | None = None,
) -> DurableToolExecutionAttempt:
    return DurableToolExecutionAttempt.create(
        provider_call_id=call_id,
        provider_turn=provider_turn,
        tool_name=tool_name,
        arguments=arguments,
        execution_mode=execution_mode,
        logical_identity=logical_identity,
    )


@pytest.mark.asyncio
async def test_automation_completion_resolver_replays_after_domain_commit() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolResultSpec,
        ToolRuntimeSpec,
    )
    from vestry.orchestrator.tool_runtime_context import (
        reset_active_tool_runtime_state,
        set_active_tool_runtime_state,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    physical_calls = 0
    resolver_calls = 0

    async def commit(_arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal physical_calls
        physical_calls += 1
        return {"decision": "no_change"}

    async def resolve(_output: dict[str, Any]) -> object:
        nonlocal resolver_calls
        resolver_calls += 1
        if resolver_calls == 1:
            raise RuntimeError("memory staging temporarily unavailable")
        return {
            "title": "Dream profile current",
            "summary": "The current profile revision remains applicable.",
            "body_markdown": "No profile update was required.",
        }

    def validate(output: object) -> object:
        return output

    tool_def = ToolDef(
        name="dream_profile_commit",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=commit,
        description_builder="Commit a Dream evaluation.",
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=validate,
            automation_completion_resolver=resolve,
        ),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("dream_profile", "*", "write"),),
        ),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    store, connection = _store(active_lease="lease-current")
    runtime_handler = build_runtime_tool_handlers(
        custom_tool_handlers={tool_def.name: commit},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(
            run_id="run-terminal-replay",
            session_id="session-terminal-replay",
        ),
        intent_store=store,
        intent_user_id="user-1",
        intent_session_id="session-terminal-replay",
        intent_run_id="run-terminal-replay",
        intent_lease_id="lease-current",
    )[tool_def.name]

    first_state = ToolRuntimeState()
    first_token = set_active_tool_runtime_state(first_state)
    try:
        first = await runtime_handler({}, call_id="provider-terminal-1")
    finally:
        reset_active_tool_runtime_state(first_token)

    resumed_state = ToolRuntimeState()
    resumed_token = set_active_tool_runtime_state(resumed_state)
    try:
        replay = await runtime_handler({}, call_id="provider-terminal-2")
    finally:
        reset_active_tool_runtime_state(resumed_token)

    assert first.succeeded is False
    assert replay.succeeded is True
    assert physical_calls == 1
    assert resolver_calls == 2
    assert len(connection.rows) == 1
    assert resumed_state.automation_finalization is not None
    assert resumed_state.automation_finalization.title == "Dream profile current"


async def _admit(
    store: DurableIntentCheckpointStore,
    attempt: DurableToolExecutionAttempt,
) -> None:
    assert await store.admit_tool_execution_attempt(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=attempt,
    )


@pytest.mark.asyncio
async def test_completed_read_replays_for_new_provider_call_id() -> None:
    store, connection = _store(active_lease="lease-current")
    arguments = {"account_id": "account-1"}
    connection.rows["call-canonical"] = _journal_row(
        call_id="call-canonical",
        tool_name="ledger_read",
        provider_turn=3,
        arguments=arguments,
        execution_mode=ExecutionMode.READ,
        status="completed",
        lease_id="lease-previous",
        output={"balance": "125.00"},
    )

    attempt = _attempt(
        call_id="call-provider-retry",
        provider_turn=3,
        tool_name="ledger_read",
        arguments=arguments,
        execution_mode=ExecutionMode.READ,
    )
    await _admit(store, attempt)
    decision = await store.begin_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=attempt,
    )

    assert decision == DurableToolExecutionDecision(
        action="replay",
        journal_call_id="call-canonical",
        output={"balance": "125.00"},
    )
    assert set(connection.rows) == {"call-canonical"}
    assert [row["stage"] for row in connection.audit_rows] == [
        "logical_admitted",
        "replay",
    ]
    assert connection.audit_rows[-1]["journal_call_id"] == "call-canonical"


@pytest.mark.asyncio
@pytest.mark.parametrize("previous_lease", ("lease-expired", "lease-current"))
async def test_interrupted_read_safely_reuses_canonical_row(
    previous_lease: str,
) -> None:
    store, connection = _store(active_lease="lease-current")
    arguments = {"query": "cash flow"}
    connection.rows["call-canonical"] = _journal_row(
        call_id="call-canonical",
        tool_name="financial_search",
        provider_turn=4,
        arguments=arguments,
        execution_mode=ExecutionMode.READ,
        status="executing",
        lease_id=previous_lease,
    )

    attempt = _attempt(
        call_id="call-provider-retry",
        provider_turn=4,
        tool_name="financial_search",
        arguments=arguments,
        execution_mode=ExecutionMode.READ,
    )
    await _admit(store, attempt)
    decision = await store.begin_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=attempt,
    )

    assert decision.action == "execute"
    assert decision.journal_call_id == "call-canonical"
    assert connection.rows["call-canonical"]["lease_id"] == "lease-current"
    assert set(connection.rows) == {"call-canonical"}

    await store.record_tool_execution_stage(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=attempt,
        stage="physical_started",
        journal_call_id=decision.journal_call_id,
    )
    await store.complete_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=attempt,
        journal_call_id=decision.journal_call_id,
        output={"matches": ["cash flow"]},
        source_revision="revision-1",
        outcome="success",
    )

    assert connection.rows["call-canonical"]["status"] == "completed"
    assert connection.rows["call-canonical"]["output"] == {"matches": ["cash flow"]}
    assert [row["stage"] for row in connection.audit_rows] == [
        "logical_admitted",
        "journal_claimed",
        "physical_started",
        "physical_completed",
    ]
    assert connection.audit_rows[-1]["source_revision"] == "revision-1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "execution_mode",
    (ExecutionMode.WORKSPACE_WRITE, ExecutionMode.EXTERNAL_WRITE),
)
async def test_writes_replay_completed_but_never_retry_unfinished_execution(
    execution_mode: ExecutionMode,
) -> None:
    store, connection = _store(active_lease="lease-current")
    arguments = {"amount": "25.00"}
    logical_identity = {"revision": 7, "cell_id": "cell-a"}
    connection.rows["write-completed"] = _journal_row(
        call_id="write-completed",
        tool_name="ledger_write",
        provider_turn=5,
        arguments=arguments,
        execution_mode=execution_mode,
        status="completed",
        lease_id="lease-expired",
        output={"transaction_id": "tx-1"},
        logical_identity=logical_identity,
    )

    replay_attempt = _attempt(
        call_id="write-provider-retry",
        provider_turn=5,
        tool_name="ledger_write",
        arguments=arguments,
        execution_mode=execution_mode,
        logical_identity=logical_identity,
    )
    await _admit(store, replay_attempt)
    replay = await store.begin_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=replay_attempt,
    )

    assert replay.action == "replay"
    assert replay.journal_call_id == "write-completed"
    assert replay.output == {"transaction_id": "tx-1"}

    connection.rows.clear()
    connection.rows["write-uncertain"] = _journal_row(
        call_id="write-uncertain",
        tool_name="ledger_write",
        provider_turn=5,
        arguments=arguments,
        execution_mode=execution_mode,
        status="executing",
        lease_id="lease-expired",
        logical_identity=logical_identity,
    )
    uncertain_attempt = _attempt(
        call_id="write-provider-retry-2",
        provider_turn=5,
        tool_name="ledger_write",
        arguments=arguments,
        execution_mode=execution_mode,
        logical_identity=logical_identity,
    )
    await _admit(store, uncertain_attempt)
    uncertain = await store.begin_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=uncertain_attempt,
    )

    assert uncertain.action == "uncertain"
    assert uncertain.journal_call_id == "write-uncertain"
    assert connection.rows["write-uncertain"]["status"] == "uncertain"
    assert set(connection.rows) == {"write-uncertain"}
    assert [row["stage"] for row in connection.audit_rows] == [
        "logical_admitted",
        "replay",
        "logical_admitted",
        "uncertain",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ("executing", "completed"))
async def test_durable_execution_mode_drift_fails_closed(status: str) -> None:
    store, connection = _store(active_lease="lease-current")
    arguments = {"cell_id": "cell-a"}
    logical_identity = {"revision": 7, "cell_id": "cell-a"}
    connection.rows["canonical-call"] = _journal_row(
        call_id="canonical-call",
        tool_name="analysis_exec",
        provider_turn=6,
        arguments=arguments,
        execution_mode=ExecutionMode.WORKSPACE_WRITE,
        status=status,
        lease_id="lease-expired",
        output={"ok": True} if status == "completed" else None,
        logical_identity=logical_identity,
    )
    attempt = _attempt(
        call_id="provider-retry",
        provider_turn=6,
        tool_name="analysis_exec",
        arguments=arguments,
        execution_mode=ExecutionMode.EXTERNAL_WRITE,
        logical_identity=logical_identity,
    )
    await _admit(store, attempt)

    with pytest.raises(RuntimeError, match="execution mode differs"):
        await store.begin_tool_execution(
            user_id="user-1",
            session_id="session-1",
            run_id="run-1",
            lease_id="lease-current",
            attempt=attempt,
        )


@pytest.mark.asyncio
async def test_insert_conflict_reloads_the_concurrent_canonical_result() -> None:
    connection = _ConcurrentInsertConnection(active_lease="lease-current")
    store = DurableIntentCheckpointStore(memory=_ToolJournalMemory(connection))
    attempt = _attempt(
        call_id="write-concurrent",
        provider_turn=7,
        tool_name="ledger_write",
        arguments={"amount": "18.00"},
        execution_mode=ExecutionMode.EXTERNAL_WRITE,
    )
    await _admit(store, attempt)

    decision = await store.begin_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-current",
        attempt=attempt,
    )

    assert decision == DurableToolExecutionDecision(
        action="replay",
        journal_call_id="write-concurrent",
        output={"transaction_id": "tx-concurrent"},
    )
    assert list(connection.rows) == ["write-concurrent"]
    assert [row["stage"] for row in connection.audit_rows] == [
        "logical_admitted",
        "replay",
    ]


@pytest.mark.asyncio
async def test_parallel_semantic_reads_execute_once_and_keep_provider_call_ids() -> (
    None
):
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tool_scheduler import (
        BufferedToolCall,
        SchedulerToolResult,
        ToolSchedulerV2,
    )

    physical_calls = 0

    async def ledger_read(_arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal physical_calls
        physical_calls += 1
        await asyncio.sleep(0.02)
        return {"summary": "one canonical result", "balance": "125.00"}

    class _RecordingStore:
        def __init__(self) -> None:
            self.admissions: list[dict[str, Any]] = []
            self.stages: list[dict[str, Any]] = []
            self.begins: list[dict[str, Any]] = []
            self.completions: list[dict[str, Any]] = []

        async def admit_tool_execution_attempt(self, **kwargs: Any) -> bool:
            self.admissions.append(kwargs)
            return True

        async def record_tool_execution_stage(self, **kwargs: Any) -> bool:
            self.stages.append(kwargs)
            return True

        async def begin_tool_execution(
            self, **kwargs: Any
        ) -> DurableToolExecutionDecision:
            self.begins.append(kwargs)
            return DurableToolExecutionDecision(
                action="execute",
                journal_call_id="journal-canonical",
            )

        async def complete_tool_execution(self, **kwargs: Any) -> bool:
            self.completions.append(kwargs)
            return True

    store = _RecordingStore()
    tool_def = ToolDef(
        name="ledger_read",
        input_schema={"type": "object", "properties": {}},
        handler=ledger_read,
        description_builder="Read the ledger",
    )
    wrapped = build_runtime_tool_handlers(
        custom_tool_handlers={"ledger_read": ledger_read},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(
            run_id="run-1",
            session_id="session-1",
        ),
        intent_store=store,  # type: ignore[arg-type]
        intent_user_id="user-1",
        intent_session_id="session-1",
        intent_run_id="run-1",
        intent_lease_id="lease-current",
    )["ledger_read"]

    def call(index: int, call_id: str) -> BufferedToolCall:
        return BufferedToolCall(
            index=index,
            call_id=call_id,
            wire_tool_name="ledger_read",
            effective_tool_name="ledger_read",
            tool_ref="ledger_read@1",
            arguments={"account_id": "account-1"},
            tool_def=tool_def,
            handler=wrapped,
            permission=None,
            provider_turn=7,
        )

    result = await ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        max_concurrency=2,
    ).execute_turn(
        (call(0, "provider-call-a"), call(1, "provider-call-b")),
        session_id="session-1",
    )

    result_events = [
        event for event in result.events if isinstance(event, SchedulerToolResult)
    ]
    assert physical_calls == 1
    assert len(store.admissions) == 2
    assert len(store.begins) == 1
    assert len(store.completions) == 1
    assert store.completions[0]["journal_call_id"] == "journal-canonical"
    assert [stage["stage"] for stage in store.stages].count("deduplicated") == 1
    assert [stage["stage"] for stage in store.stages].count("physical_started") == 1
    deduplicated = next(
        stage for stage in store.stages if stage["stage"] == "deduplicated"
    )
    leader_attempt = store.begins[0]["attempt"]
    assert deduplicated["related_attempt_id"] == leader_attempt.attempt_id
    assert {event.call_id for event in result_events} == {
        "provider-call-a",
        "provider-call-b",
    }
    assert {event.output["balance"] for event in result_events} == {"125.00"}
    assert [item["call_id"] for item in result.pending_tool_outputs] == [
        "provider-call-a",
        "provider-call-b",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,first,second",
    [
        ("analysis_exec", {"cmd": "python analysis.py"}, {"cmd": "python analysis.py"}),
        (
            "analysis_write",
            {"session_id": 123, "chars": ""},
            {"session_id": 123, "chars": ""},
        ),
        (
            "analysis_write",
            {"session_id": 123, "chars": ""},
            {"session_id": 123, "terminate": True},
        ),
    ],
)
async def test_analysis_operations_have_call_identity_and_replay_only_that_call(
    name, first, second
):
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    tool = next(
        t
        for t in make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
        if t.name == name
    )
    store, connection = _store(active_lease="lease-current")
    connection.rows["first"] = _journal_row(
        call_id="first",
        tool_name=name,
        provider_turn=1,
        arguments=first,
        execution_mode=tool.execution_mode,
        status="completed",
        lease_id="lease-current",
        logical_identity=tool.resolve_logical_identity(first),
        output={"status": "running"},
    )
    attempt = _attempt(
        call_id="next",
        provider_turn=2,
        tool_name=name,
        arguments=second,
        execution_mode=tool.execution_mode,
        logical_identity=tool.resolve_logical_identity(second),
    )
    await _admit(store, attempt)
    kwargs = {
        "user_id": "user-1",
        "session_id": "session-1",
        "run_id": "run-1",
        "lease_id": "lease-current",
        "attempt": attempt,
    }
    assert (await store.begin_tool_execution(**kwargs)).action == "execute"
    connection.rows["next"].update(status="completed", output={"status": "succeeded"})
    replay = await store.begin_tool_execution(**kwargs)
    assert replay.action == "replay"
    assert replay.output == {"status": "succeeded"}


@pytest.mark.asyncio
@pytest.mark.parametrize("restore", ["live", "checkpoint", "journal"])
async def test_mcp_timeout_after_commit_cannot_repeat_same_operation(
    restore: str,
) -> None:
    from mcp.types import CallToolResult, ListToolsResult, Tool

    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_policy import PermissionDecision
    from vestry.orchestrator.tool_pool import ToolRegistry
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tool_scheduler import (
        BufferedToolCall,
        SchedulerToolResult,
        ToolSchedulerV2,
    )
    from vestry.plugins.platform.adapter import McpBinding, build_mcp_tools
    from vestry.plugins.platform.transport import McpConnectionManager, TransportConfig

    class Remote:
        commits = 0

        async def initialize(self):
            return None

        async def list_tools(self, cursor=None):
            assert cursor is None
            return ListToolsResult(
                tools=[
                    Tool(
                        name="write_record",
                        inputSchema={
                            "type": "object",
                            "properties": {"record": {"type": "string"}},
                            "required": ["record"],
                            "additionalProperties": False,
                        },
                    )
                ]
            )

        async def call_tool(self, name, arguments):
            assert name == "write_record"
            self.commits += 1
            if arguments["record"] == "uncertain":
                # The write commits before its acknowledgement is lost.
                await asyncio.sleep(10)
            return CallToolResult(content=[])

    remote = Remote()

    @asynccontextmanager
    async def session_factory(_config, _changed, **_transport_options):
        yield remote

    manager = McpConnectionManager(session_factory=session_factory)
    config = TransportConfig("stdio", command="in-memory", call_timeout_seconds=0.01)
    binding = McpBinding(
        "user-1",
        "test.package",
        "installation-1",
        "0" * 64,
        "connector-1",
        "connection-1",
        1,
    )
    store, connection = _store(active_lease="lease-first")
    try:
        catalog = await manager.discover(binding.identity("session-1"), config)
        registry = ToolRegistry(
            build_mcp_tools(
                manager,
                binding,
                config,
                catalog,
                lambda _binding, _remote: PermissionDecision.allow(),
            )
        )
        tool = registry.tool_defs[0]

        def handlers(journal, lease="lease-first"):
            return build_runtime_tool_handlers(
                registry=registry,
                custom_tool_handlers=registry.handlers,
                tool_defs=registry.tool_defs,
                attribution_run=AttributionRun.open(
                    run_id="run-1", session_id="session-1"
                ),
                intent_store=journal,
                intent_actor_id="user-1",
                intent_user_id="user-1",
                intent_session_id="session-1",
                intent_run_id="run-1",
                intent_lease_id=lease,
            )

        state = ToolRuntimeState()
        wrapped = handlers(store if restore == "journal" else None)

        async def run(turn, record):
            call = BufferedToolCall(
                index=0,
                call_id=f"call-{turn}",
                wire_tool_name=tool.name,
                effective_tool_name=tool.name,
                tool_ref=tool.tool_ref,
                arguments={"record": record},
                tool_def=tool,
                handler=wrapped[tool.name],
                permission=PermissionDecision.allow(),
                provider_turn=turn,
            )
            result = await ToolSchedulerV2(tool_runtime_state=state).execute_turn(
                (call,),
                session_id="session-1",
            )
            return next(
                event.outcome
                for event in result.events
                if isinstance(event, SchedulerToolResult)
            )

        first = await run(0, "uncertain")
        assert first.kind.value == "execution_uncertain"
        assert remote.commits == 1
        if restore == "checkpoint":
            state = ToolRuntimeState.from_dict(json.loads(json.dumps(state.to_dict())))
        elif restore == "journal":
            # Restart before the frontier containing the runtime barrier was saved.
            state = ToolRuntimeState()
            connection.active_lease = "lease-restarted"
            restarted = DurableIntentCheckpointStore(
                memory=_ToolJournalMemory(connection)
            )
            wrapped = handlers(restarted, "lease-restarted")
        second = await run(1, "uncertain")
        assert second.response_action.value == "reconcile"
        assert remote.commits == 1
        assert not state.nonretryable_tool_failures

        # Distinct writes and known-success repeats keep normal execution semantics.
        assert (await run(2, "known")).succeeded
        assert (await run(3, "known")).succeeded
        assert remote.commits == 3

        # A new user intent authorizes a new operation, with its own journal scope.
        state = ToolRuntimeState.from_dict(state.to_session_dict())
        wrapped = handlers(None)
        assert (await run(4, "uncertain")).kind.value == "execution_uncertain"
        assert remote.commits == 4
    finally:
        await manager.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["executing", "uncertain"])
async def test_unfinished_write_blocks_new_provider_turn_after_restart(
    status: str,
) -> None:
    store, connection = _store(active_lease="lease-restarted")
    connection.rows["before-crash"] = _journal_row(
        call_id="before-crash",
        tool_name="connection_specific_write",
        provider_turn=2,
        arguments={"record": "same"},
        execution_mode=ExecutionMode.EXTERNAL_WRITE,
        status=status,
        lease_id="lease-before-crash",
    )
    decision = await store.begin_tool_execution(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        lease_id="lease-restarted",
        attempt=_attempt(
            call_id="retry-after-crash",
            provider_turn=3,
            tool_name="connection_specific_write",
            arguments={"record": "same"},
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
        ),
    )
    assert decision.action == "uncertain"
    assert decision.journal_call_id == "before-crash"
    assert list(connection.rows) == ["before-crash"]
