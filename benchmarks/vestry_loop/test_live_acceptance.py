from __future__ import annotations

import asyncio
import hashlib
import json
import re
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vestry_loop.live_acceptance import (
    AcceptanceConfig,
    AccountingBarrierEvidence,
    ArmConfig,
    AttemptSpec,
    BenchmarkCase,
    CalculatedCostPricing,
    CaseStep,
    ConfigError,
    ExpectedStep,
    PostgresAccountingStore,
    PreflightError,
    ProtocolError,
    ProviderAttemptEvidence,
    ProviderMeteredUsage,
    QuiescenceConfig,
    StepObservation,
    SuiteManifest,
    ToolCallFingerprint,
    UsageSnapshot,
    _accounting_barrier_complete,
    _provider_attempt_evidence,
    build_alternating_schedule,
    build_summary,
    collect_step,
    load_cases,
    run_attempt,
    sanitized_run_manifest,
)

HERE = Path(__file__).resolve().parent

FAKE_FIXTURE_ROWS = [
    {
        "external_ref": "fixture-1",
        "type": "expense",
        "amount": "128.00",
        "currency": "HKD",
        "date": "2026-07-22",
        "description": "synthetic benchmark row",
        "tags": "[]",
        "account_name": "Cash",
        "counter_account_name": None,
        "category_name": "Dining",
        "reporting_currency": "HKD",
    }
]
FAKE_FIXTURE_SHA256 = hashlib.sha256(
    json.dumps(
        FAKE_FIXTURE_ROWS,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
).hexdigest()


def _metered_usage(
    *, input_tokens: int = 10, cached_input_tokens: int = 2, output_tokens: int = 3
) -> dict[str, int]:
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_input_tokens,
        "output_tokens": output_tokens,
        "reasoning_tokens": 1,
    }


def _provider_attempt_payload() -> dict[str, Any]:
    return {
        "started": 1,
        "completed": 1,
        "failed": 0,
        "cancelled": 0,
        "retried": 0,
        "in_flight": 0,
        "usage_reported_attempts": 1,
        "usage_missing_attempts": 0,
        "unknown_usage_attempts": 0,
        "provider_usage_evaluable": True,
        "usage": _metered_usage(),
    }


class FakeWebSocket:
    subprotocol = "vestry.v1"

    def __init__(self, messages: list[dict[str, Any]]) -> None:
        self.messages = list(messages)
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))

    async def recv(self) -> str:
        if not self.messages:
            await asyncio.Future()
        return json.dumps(self.messages.pop(0))


class FakeUsageStore:
    def __init__(self, snapshot: UsageSnapshot) -> None:
        self.snapshot = snapshot
        self.calls: list[dict[str, Any]] = []

    async def begin_action(self, *, user_id: str) -> int:
        assert user_id
        return 0

    async def collect_action(self, **kwargs: Any) -> UsageSnapshot:
        self.calls.append(kwargs)
        return self.snapshot

    async def close(self) -> None:
        return None


class _FakeTransaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _FakeAcquire:
    def __init__(self, connection: _FakeAccountingConnection) -> None:
        self.connection = connection

    async def __aenter__(self) -> _FakeAccountingConnection:
        return self.connection

    async def __aexit__(self, *_args: object) -> None:
        return None


class _FakeAccountingConnection:
    def __init__(self, *, kind: str) -> None:
        self.kind = kind
        self.sql: list[str] = []

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction()

    async def execute(self, sql: str, *_args: Any) -> None:
        self.sql.append(sql)

    async def fetchval(self, sql: str, value: str) -> str | int:
        self.sql.append(sql)
        if "COUNT(*)" in sql:
            return 1
        relation = value
        return f"{'app' if self.kind == 'usage' else 'memory'}.{relation}"

    async def fetch(self, sql: str, *_args: Any) -> list[dict[str, Any]]:
        self.sql.append(sql)
        if self.kind == "usage":
            if "FROM current_transactions t" in sql:
                return list(FAKE_FIXTURE_ROWS)
            assert "ai_usage_events" in sql
            assert "rag_intent_tool_execution_attempts" not in sql
            return [
                {
                    "scenario": "chat",
                    "provider": "glm",
                    "model": "glm-5.1",
                    "reasoning_effort": None,
                    "requests": 1,
                    "input_tokens": 10,
                    "cached_tokens": 2,
                    "output_tokens": 3,
                    "reasoning_tokens": 1,
                }
            ]
        assert "rag_intent_tool_execution_attempts" in sql
        assert "ai_usage_events" not in sql
        rows: list[dict[str, Any]] = []
        for attempt_id in ("attempt-1", "attempt-2"):
            for stage in (
                "logical_admitted",
                "journal_claimed",
                "physical_started",
                "physical_completed",
            ):
                rows.append(
                    {
                        "attempt_id": attempt_id,
                        "provider_turn": 0,
                        "tool_name": "quant_get_balance",
                        "arguments_hash": "sha256:" + "a" * 64,
                        "semantic_key": "quant_get_balance:fixture",
                        "read_only": True,
                        "stage": stage,
                        "source_revision": (
                            "fixture-v1" if stage == "physical_completed" else None
                        ),
                    }
                )
        return rows


class _FakeAccountingPool:
    def __init__(self, *, kind: str) -> None:
        self.connection = _FakeAccountingConnection(kind=kind)

    def acquire(self) -> _FakeAcquire:
        return _FakeAcquire(self.connection)

    async def close(self) -> None:
        return None


def _manifest(*, minimum_pairs: int = 1, profile: str = "performance") -> SuiteManifest:
    audit = profile == "execution_audit"
    return SuiteManifest(
        suite_id="unit-suite",
        suite_profile=profile,  # type: ignore[arg-type]
        accounting_observer_contract_sha256="b" * 64,
        execution_audit_contract_sha256=("a" * 64 if audit else None),
        arms=(
            ArmConfig(
                arm_id="old",
                base_url="http://old.invalid",
                runtime_sha="oldsha",
                runtime_semantics_sha="old-semantics",
                accounting_observer_sha="old-accounting-observer",
                accounting_observer_calibration_sha256="c" * 64,
                accounting_observer_calibration_iterations=10_000,
                accounting_observer_overhead_p50_us=1.0,
                accounting_observer_overhead_p95_us=2.0,
                execution_audit_observer_sha=("old-observer" if audit else None),
                access_token_env="OLD_TOKEN",
                usage_database_dsn_env="OLD_USAGE_DSN",
                journal_database_dsn_env="OLD_JOURNAL_DSN",
                benchmark_user_id_env="OLD_USER",
                ledger_fixture_row_count=874,
                ledger_fixture_sha256=(
                    "560abebf11b1ca179d7b52f80f4d3a908d9263d4a904c08286e0caf2af06bf41"
                ),
            ),
            ArmConfig(
                arm_id="new",
                base_url="http://new.invalid",
                runtime_sha="newsha",
                runtime_semantics_sha="new-semantics",
                accounting_observer_sha="new-accounting-observer",
                accounting_observer_calibration_sha256="d" * 64,
                accounting_observer_calibration_iterations=10_000,
                accounting_observer_overhead_p50_us=1.0,
                accounting_observer_overhead_p95_us=2.0,
                execution_audit_observer_sha=("new-observer" if audit else None),
                access_token_env="NEW_TOKEN",
                usage_database_dsn_env="NEW_USAGE_DSN",
                journal_database_dsn_env="NEW_JOURNAL_DSN",
                benchmark_user_id_env="NEW_USER",
                ledger_fixture_row_count=874,
                ledger_fixture_sha256=(
                    "560abebf11b1ca179d7b52f80f4d3a908d9263d4a904c08286e0caf2af06bf41"
                ),
            ),
        ),
        provider="glm",
        model="glm-5.1",
        model_profile_id="glm-5.1-thinking",
        reasoning_mode="none",
        allowed_provider_models=("glm:glm-5.1",),
        required_scenario_provider_models=("chat|glm:glm-5.1",),
        calculated_cost_pricing=CalculatedCostPricing.parse(
            {
                "schema_version": "vestry-calculated-cost.v1",
                "provider": "glm",
                "model": "glm-5.1",
                "source_url": "https://docs.z.ai/guides/overview/pricing",
                "usage_source_url": (
                    "https://docs.z.ai/api-reference/llm/chat-completion"
                ),
                "verified_on": "2026-07-22",
                "rate_unit": "USD_per_million_provider_metered_tokens",
                "rates_per_million_tokens": {
                    "input_uncached": "1.4",
                    "cached_input": "0.26",
                    "output": "4.4",
                },
                "reasoning_token_treatment": "included_in_output_tokens",
            },
            path="test.pricing",
        ),
        concurrency=1,
        repetitions=1,
        warmups=0,
        request_timeout_seconds=2,
        health_timeout_seconds=2,
        terminal_grace_ms=0,
        history_poll_timeout_seconds=2,
        quiescence=QuiescenceConfig(
            timeout_seconds=2,
            minimum_wait_seconds=0,
            poll_interval_seconds=0.05,
            stable_polls=2,
        ),
        acceptance=AcceptanceConfig(
            min_successful_pairs_per_cell=minimum_pairs,
            bootstrap_iterations=100,
            require_minimum_gain_ci=False,
        ),
        controls={"retry_policy": "fixed"},
        environment={"lock_hash": "fixed"},
    )


def _case() -> BenchmarkCase:
    return BenchmarkCase(
        case_id="D1",
        weight=1.0,
        steps=(
            CaseStep(
                step_id="greeting",
                query="你好!",
                measured=True,
                mode="new",
                interaction_from_step=None,
                expected_active_tip_from_step=None,
                permission_decision="none",
                repeat=1,
                current_route="/chat",
                active_ledger_id=None,
                enable_web_search=False,
                expected=ExpectedStep(max_tool_calls=0),
            ),
        ),
        forbidden_sentinels=("SIBLING_ONLY_SENTINEL",),
    )


def _event(sequence: int, event: str, **payload: Any) -> dict[str, Any]:
    return {
        "type": "event",
        "seq": sequence + 1,
        "data": {
            "event": event,
            "run_id": "run-1",
            "sequence": sequence,
            **payload,
        },
    }


def _transient(sequence: int, event: str, **payload: Any) -> dict[str, Any]:
    return {
        "type": "transient_event",
        "data": {
            "event": event,
            "run_id": "run-1",
            "sequence": sequence,
            **payload,
        },
    }


def test_collect_step_tracks_permission_tools_and_privacy_safe_fingerprints() -> None:
    case = replace(
        _case(),
        steps=(
            replace(
                _case().steps[0],
                permission_decision="approve",
                expected=ExpectedStep(min_tool_calls=1, min_permission_requests=1),
            ),
        ),
    )
    step = case.steps[0]
    messages = [
        _event(0, "run_started", input="raw prompt must not survive"),
        _event(
            1,
            "tool_call",
            call_id="call-secret",
            tool_name="ledger_balance_read",
            provider_turn=0,
            arguments={"account_id": "private-argument"},
            display={"capability_kind": "read"},
        ),
        _event(
            2,
            "tool_permission_request",
            call_id="call-secret",
            tool_name="ledger_balance_read",
        ),
        _event(
            3,
            "tool_result",
            call_id="call-secret",
            tool_name="ledger_balance_read",
            status="success",
            output={"balance": "private-output"},
        ),
        _event(4, "answer_document", document={"blocks": []}),
        _event(5, "run_completed", output={"usage": {}}),
    ]
    socket = FakeWebSocket(messages)
    result = asyncio.run(
        collect_step(
            socket,
            case=case,
            step=step,
            arm_id="new",
            repetition=0,
            warmup=False,
            session_id="session-1",
            model_profile_id="glm-5.1-thinking",
            interaction_id=None,
            expected_active_tip_interaction_id=None,
            timeout_seconds=2,
        )
    )

    assert result.successful is True
    assert result.runtime_sequences == tuple(range(6))
    assert result.permission_requests == 1
    assert result.permission_resolutions_sent == 1
    assert socket.sent[1] == {
        "approved": True,
        "call_id": "call-secret",
        "op": "tool_permission",
    }
    serialized = json.dumps(result.public_dict())
    assert "private-argument" not in serialized
    assert "private-output" not in serialized
    assert "raw prompt must not survive" not in serialized
    assert result.tool_calls[0].semantic_fingerprint.startswith("sha256:")
    assert result.tool_results[0].output_fingerprint.startswith("sha256:")


def test_collect_step_merges_transient_and_persisted_reasoning_sequence() -> None:
    messages = [
        _event(0, "run_started"),
        _transient(
            1,
            "reasoning_delta",
            window_id="window-1",
            provider_turn=0,
            chunk_seq=0,
            delta="private reasoning",
        ),
        _event(
            1,
            "reasoning_delta",
            window_id="window-1",
            provider_turn=0,
            chunk_seq=0,
            delta="private reasoning",
        ),
        _event(2, "answer_document", document={"blocks": []}),
        _event(3, "run_completed", output={}),
    ]
    result = asyncio.run(
        collect_step(
            FakeWebSocket(messages),
            case=_case(),
            step=_case().steps[0],
            arm_id="new",
            repetition=0,
            warmup=False,
            session_id="session-1",
            model_profile_id="glm-5.1-thinking",
            interaction_id=None,
            expected_active_tip_interaction_id=None,
            timeout_seconds=2,
        )
    )

    assert result.runtime_sequences == (0, 1, 2, 3)
    assert dict(result.event_counts)["reasoning_delta"] == 1
    assert result.persisted_global_sequences == (1, 2, 3, 4)
    assert result.runtime_sequence_ok is True


def test_collect_step_rejects_out_of_order_runtime_sequence() -> None:
    result = asyncio.run(
        collect_step(
            FakeWebSocket(
                [
                    _event(0, "run_started"),
                    _event(2, "answer_document", document={"blocks": []}),
                    _event(1, "run_completed", output={}),
                ]
            ),
            case=_case(),
            step=_case().steps[0],
            arm_id="new",
            repetition=0,
            warmup=False,
            session_id="session-1",
            model_profile_id="glm-5.1-thinking",
            interaction_id=None,
            expected_active_tip_interaction_id=None,
            timeout_seconds=2,
        )
    )

    assert result.runtime_sequences == (0, 2, 1)
    assert result.runtime_sequence_ok is False
    assert result.successful is False


def test_accounting_barrier_requires_seal_reconciliation_and_no_failures() -> None:
    base = {
        "contract_version": "vestry.run-accounting-barrier.v1",
        "contract_fingerprint": (
            "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
        ),
        "run_id": "run-1",
        "session_id": "session-1",
        "terminal_event": "run_completed",
        "quiescent": True,
        "expected_jobs": 3,
        "registered_jobs": 3,
        "terminal_jobs": 3,
        "failed_jobs": 0,
        "cancelled_jobs": 0,
        "manifest_fingerprint": "sha256:" + "a" * 64,
        "job_kind_summaries": {
            "session_title": {
                "expected_jobs": 3,
                "registered_jobs": 3,
                "terminal_jobs": 3,
                "failed_jobs": 0,
                "cancelled_jobs": 0,
            }
        },
        "updated_at": "2026-07-22T00:00:00Z",
    }
    assert (
        _accounting_barrier_complete(
            {**base, "sealed": False, "quiescent": False},
            run_id="run-1",
            session_id="session-1",
        )
        is False
    )
    assert _accounting_barrier_complete(
        {**base, "sealed": True}, run_id="run-1", session_id="session-1"
    )
    with pytest.raises(ProtocolError, match="task failed"):
        failed_summary = {
            **base["job_kind_summaries"]["session_title"],
            "failed_jobs": 1,
        }
        _accounting_barrier_complete(
            {
                **base,
                "sealed": True,
                "failed_jobs": 1,
                "job_kind_summaries": {"session_title": failed_summary},
            },
            run_id="run-1",
            session_id="session-1",
        )


def test_provider_attempt_evidence_rejects_retry_or_missing_terminal_usage() -> (
    None
):
    complete = _provider_attempt_evidence(
        _provider_attempt_payload(),
        terminal_usage=_metered_usage(),
    )
    assert complete.strict_usage_complete is True

    retried = replace(
        complete,
        started=2,
        failed=1,
        retried=1,
        unknown_usage_attempts=1,
        provider_usage_evaluable=False,
    )
    assert retried.strict_usage_complete is False
    missing_usage = replace(
        complete,
        usage_reported_attempts=0,
        usage_missing_attempts=1,
        provider_usage_evaluable=False,
    )
    assert missing_usage.strict_usage_complete is False
    mismatched_terminal = _provider_attempt_evidence(
        _provider_attempt_payload(),
        terminal_usage=_metered_usage(output_tokens=4),
    )
    assert mismatched_terminal.strict_usage_complete is False


def test_calculated_cost_uses_frozen_glm_rates_without_double_counting_reasoning() -> (
    None
):
    pricing = _manifest().calculated_cost_pricing
    assert (
        pricing.calculate_nano_usd(
            input_tokens=10,
            cached_input_tokens=2,
            output_tokens=3,
        )
        == 24_920
    )
    assert pricing.reasoning_token_treatment == "included_in_output_tokens"


def test_provider_attempt_evidence_rejects_zero_run_output_usage() -> None:
    payload = _provider_attempt_payload()
    payload["usage"] = _metered_usage(output_tokens=0)
    terminal = _provider_attempt_evidence(
        payload,
        terminal_usage=_metered_usage(output_tokens=0),
    )
    assert terminal.provider_usage_evaluable is True
    assert terminal.strict_usage_complete is False


def test_run_attempt_uses_mock_ws_history_and_usage_store() -> None:
    case = _case()
    socket = FakeWebSocket(
        [
            {"type": "replay_complete", "seq": 0, "transcript_source": "events"},
            {
                "type": "session_state",
                "session_id": "placeholder",
                "active_tip_interaction_id": None,
                "feedback_votes": {},
                "interactions": [],
            },
            _event(0, "run_started", input="你好!"),
            _event(1, "answer_document", document={"blocks": []}),
            _event(
                2,
                "run_completed",
                output={
                    "usage": _metered_usage(),
                    "provider_attempts": _provider_attempt_payload(),
                },
            ),
        ]
    )
    usage = UsageSnapshot(
        usage_available=True,
        journal_available=True,
        quiesced=True,
        provider_requests=1,
        input_tokens=10,
        cached_input_tokens=2,
        output_tokens=3,
        reasoning_tokens=1,
        scenario_counts=(("chat", 1),),
        scenario_input_tokens=(("chat", 10),),
        scenario_cached_input_tokens=(("chat", 2),),
        scenario_output_tokens=(("chat", 3),),
        scenario_reasoning_tokens=(("chat", 1),),
        provider_model_counts=(("glm:glm-5.1", 1),),
    )
    store = FakeUsageStore(usage)
    history_calls: list[dict[str, Any]] = []
    barrier_calls: list[dict[str, Any]] = []

    @asynccontextmanager
    async def connector(_url: str, **_kwargs: Any):
        # The production subscribe session id is generated inside run_attempt.
        original_send = socket.send

        async def send(message: str) -> None:
            payload = json.loads(message)
            if payload.get("op") == "subscribe":
                socket.messages[1]["session_id"] = payload["session_id"]
            await original_send(message)

        socket.send = send  # type: ignore[method-assign]
        yield socket

    async def history_waiter(*_args: Any, **kwargs: Any) -> None:
        history_calls.append(kwargs)

    async def barrier_waiter(
        *_args: Any, **kwargs: Any
    ) -> AccountingBarrierEvidence:
        barrier_calls.append(kwargs)
        return AccountingBarrierEvidence(
            available=True,
            contract_version="vestry.run-accounting-barrier.v1",
            contract_fingerprint=(
                "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
            ),
            terminal_event="run_completed",
            manifest_fingerprint="sha256:" + "a" * 64,
        )

    observations = asyncio.run(
        run_attempt(
            AttemptSpec(case=case, arm_id="new", repetition=0, warmup=False),
            manifest=_manifest(),
            token="never-persist-this-token",
            user_id="benchmark-user",
            usage_store=store,
            websocket_connector=connector,
            history_waiter=history_waiter,
            background_barrier_waiter=barrier_waiter,
        )
    )

    assert len(observations) == 1
    assert observations[0].usage.calculated_cost_nano_usd == 24_920
    assert observations[0].provider_attempts.strict_usage_complete
    assert len(store.calls) == 1
    assert len(history_calls) == 1
    assert len(barrier_calls) == 1
    assert barrier_calls[0]["run_id"] == "run-1"
    assert socket.sent[0]["op"] == "subscribe"
    assert socket.sent[1]["op"] == "user_turn"


def test_accounting_store_uses_independent_usage_and_journal_databases() -> None:
    usage_pool = _FakeAccountingPool(kind="usage")
    journal_pool = _FakeAccountingPool(kind="journal")
    store = PostgresAccountingStore(
        usage_pool=usage_pool,
        journal_pool=journal_pool,
    )

    async def exercise() -> UsageSnapshot:
        await store.preflight(
            user_id="benchmark-user",
            ledger_fixture_row_count=1,
            ledger_fixture_sha256=FAKE_FIXTURE_SHA256,
            require_execution_audit=True,
        )
        return await store._snapshot(
            user_id="benchmark-user",
            session_id="session-1",
            run_id="run-1",
            usage_request_count_before=0,
        )

    snapshot = asyncio.run(exercise())
    assert snapshot.usage_available is True
    assert snapshot.journal_available is True
    assert snapshot.input_tokens == 10
    assert snapshot.cached_input_tokens == 2
    assert snapshot.output_tokens == 3
    assert snapshot.reasoning_tokens == 1
    assert snapshot.duplicate_read_physical_executions == 1
    assert snapshot.incomplete_execution_audits == 0
    assert any("ai_usage_events" in sql for sql in usage_pool.connection.sql)
    assert not any(
        "rag_intent_tool_execution_attempts" in sql for sql in usage_pool.connection.sql
    )
    assert any(
        "rag_intent_tool_execution_attempts" in sql
        for sql in journal_pool.connection.sql
    )
    assert not any("ai_usage_events" in sql for sql in journal_pool.connection.sql)


def test_accounting_preflight_fails_closed_on_fixture_mismatch() -> None:
    store = PostgresAccountingStore(
        usage_pool=_FakeAccountingPool(kind="usage"),
        journal_pool=_FakeAccountingPool(kind="journal"),
    )

    with pytest.raises(PreflightError, match="fixture hash"):
        asyncio.run(
            store.preflight(
                user_id="benchmark-user",
                ledger_fixture_row_count=1,
                ledger_fixture_sha256="0" * 64,
                require_execution_audit=True,
            )
        )


def _observation(
    arm: str,
    *,
    latency: float,
    cost: int,
    duplicate_reads: int,
) -> StepObservation:
    usage = UsageSnapshot(
        usage_available=True,
        journal_available=True,
        quiesced=True,
        provider_requests=1,
        input_tokens=cost,
        output_tokens=cost,
        calculated_cost_nano_usd=cost * 5_800,
        scenario_counts=(("chat", 1),),
        scenario_input_tokens=(("chat", cost),),
        scenario_output_tokens=(("chat", cost),),
        provider_model_counts=(("glm:glm-5.1", 1),),
        scenario_provider_model_counts=(("chat|glm:glm-5.1", 1),),
        scenario_provider_model_effort_counts=(("chat|glm:glm-5.1|none", 1),),
        logical_read_attempts=2,
        physical_read_executions=2 + duplicate_reads,
        duplicate_read_physical_executions=duplicate_reads,
    )
    tool_calls = tuple(
        ToolCallFingerprint(
            call_id_hash=f"call-{index}",
            semantic_fingerprint="same-read",
            tool_name="quant_get_balance",
            provider_turn=0,
            capability_kind="read",
        )
        for index in range(2)
    )
    return StepObservation(
        case_id="D1",
        step_id="greeting",
        arm_id=arm,  # type: ignore[arg-type]
        repetition=0,
        warmup=False,
        measured=True,
        weight=1.0,
        session_id=f"session-{arm}",
        run_id=f"run-{arm}",
        client_turn_id=f"client-{arm}",
        started_at="2026-07-22T00:00:00Z",
        terminal_at="2026-07-22T00:00:01Z",
        terminal_event="run_completed",
        e2e_ms=latency,
        ttft_ms=latency / 2,
        run_started_ms=1.0,
        event_counts=(("run_completed", 1), ("run_started", 1)),
        runtime_sequences=(0, 1),
        persisted_global_sequences=(1, 2),
        tool_calls=tool_calls,
        tool_results=(),
        permission_requests=0,
        permission_resolutions_sent=0,
        answer_fingerprint="hash",
        sentinel_hits=(),
        terminal_contract_ok=True,
        runtime_sequence_ok=True,
        global_sequence_ok=True,
        quality_ok=True,
        quality_failures=(),
        usage=usage,
        provider_attempts=ProviderAttemptEvidence(
            available=True,
            started=1,
            completed=1,
            usage_reported_attempts=1,
            provider_usage_evaluable=True,
            usage=ProviderMeteredUsage(
                input_tokens=cost,
                output_tokens=cost,
            ),
            terminal_usage_matches=True,
        ),
        accounting_barrier=AccountingBarrierEvidence(
            available=True,
            contract_version="vestry.run-accounting-barrier.v1",
            contract_fingerprint=(
                "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
            ),
            terminal_event="run_completed",
            manifest_fingerprint="sha256:" + "a" * 64,
        ),
    )


def test_summary_requires_live_cost_and_passes_real_paired_gains() -> None:
    summary = build_summary(
        _manifest(),
        [_case()],
        [
            _observation("old", latency=100, cost=100, duplicate_reads=2),
            _observation("new", latency=90, cost=90, duplicate_reads=0),
        ],
    )

    assert summary["metrics"]["cost"]["gain"] == 0.1
    assert summary["metrics"]["e2e_ms"]["p50"]["gain"] == 0.1
    assert "duplicate_safe_read_reduction" not in summary["gates"]
    assert summary["overall_pass"] is True

    audit_summary = build_summary(
        _manifest(profile="execution_audit"),
        [_case()],
        [
            _observation("old", latency=100, cost=100, duplicate_reads=2),
            _observation("new", latency=90, cost=90, duplicate_reads=0),
        ],
    )
    assert audit_summary["gates"]["duplicate_safe_read_reduction"]["pass"]
    assert "cost_gain" not in audit_summary["gates"]
    assert audit_summary["overall_pass"] is True

    without_usage = replace(
        _observation("new", latency=90, cost=90, duplicate_reads=0),
        usage=UsageSnapshot(),
    )
    failed = build_summary(
        _manifest(),
        [_case()],
        [
            _observation("old", latency=100, cost=100, duplicate_reads=2),
            without_usage,
        ],
    )
    assert failed["metrics"]["cost"]["evaluable"] is False
    assert failed["overall_pass"] is False


def test_summary_excludes_unsuccessful_pairs_and_keeps_ttft_paired() -> None:
    good_old = _observation("old", latency=100, cost=100, duplicate_reads=2)
    good_new = _observation("new", latency=90, cost=90, duplicate_reads=0)
    bad_old = replace(
        good_old,
        repetition=1,
        e2e_ms=10_000,
        ttft_ms=None,
        quality_ok=False,
        quality_failures=("required_answer_fact_missing",),
    )
    bad_new = replace(good_new, repetition=1, e2e_ms=1, ttft_ms=1)

    summary = build_summary(
        _manifest(),
        [_case()],
        [good_old, good_new, bad_old, bad_new],
    )

    assert summary["metrics"]["e2e_ms"]["p50"]["gain"] == 0.1
    assert summary["gates"]["complete_pairs"]["unsuccessful_pair_keys"] == [
        "D1:greeting:1"
    ]
    assert summary["gates"]["complete_pairs"]["pass"] is False

    no_paired_ttft = build_summary(
        _manifest(),
        [_case()],
        [replace(good_old, ttft_ms=None), good_new],
    )
    assert no_paired_ttft["metrics"]["ttft_ms"]["p50"]["gain"] is None
    assert no_paired_ttft["metrics"]["ttft_ms"]["p50"]["paired_sample_count"] == 0


def test_schedule_alternates_old_new_and_reverses_each_pair() -> None:
    schedule = build_alternating_schedule([_case()], repetitions=3, warmups=0)
    assert [item.arm_id for item in schedule] == [
        "old",
        "new",
        "new",
        "old",
        "old",
        "new",
    ]


def test_examples_load_and_sanitized_manifest_never_copies_sensitive_values(
    monkeypatch,
) -> None:
    manifest_path = HERE / "live_manifest.example.json"
    cases_path = HERE / "live_cases.example.json"
    manifest = SuiteManifest.load(manifest_path)
    audit_manifest = SuiteManifest.load(HERE / "live_manifest.audit.example.json")
    cases = load_cases(cases_path)
    assert manifest.suite_profile == "performance"
    assert audit_manifest.suite_profile == "execution_audit"
    assert (
        hashlib.sha256(
            (HERE / "accounting_observer_contract.json").read_bytes()
        ).hexdigest()
        == manifest.accounting_observer_contract_sha256
    )
    assert {case.case_id for case in cases} == {
        "D1",
        "D2",
        "R1",
        "R2",
        "C1",
        "P1",
        "B1",
    }
    assert len(next(case for case in cases if case.case_id == "C1").steps) == 11
    direct = next(case for case in cases if case.case_id == "D1").steps[0]
    assert direct.expected.for_arm("old").max_retrieval_events is None
    assert direct.expected.for_arm("new").max_retrieval_events == 0
    context_case = next(case for case in cases if case.case_id == "C1")
    context_probe = context_case.steps[-1]
    forbidden_pattern = context_probe.expected.answer_must_not_match_regex[0]
    assert re.search(forbidden_pattern, "C1_FACT[10]") is None
    assert re.search(forbidden_pattern, "C1_FACT[9]") is not None
    branch_case = next(case for case in cases if case.case_id == "B1")
    branch_probe = branch_case.steps[-1]
    sibling_sentinel = branch_case.forbidden_sentinels[0]
    assert sibling_sentinel not in branch_probe.query
    assert branch_probe.interaction_from_step == "branch_root"
    assert branch_probe.expected_active_tip_from_step == "discarded_sibling"

    monkeypatch.setenv("VESTRY_OLD_BENCH_TOKEN", "old-super-secret-token")
    monkeypatch.setenv("VESTRY_NEW_BENCH_TOKEN", "new-super-secret-token")
    monkeypatch.setenv(
        "VESTRY_OLD_BENCH_USAGE_DSN", "postgresql://old:secret@ledger/vestry"
    )
    monkeypatch.setenv(
        "VESTRY_OLD_BENCH_JOURNAL_DSN", "postgresql://old:secret@rag/vestry"
    )
    monkeypatch.setenv(
        "VESTRY_NEW_BENCH_USAGE_DSN", "postgresql://new:secret@ledger/vestry"
    )
    monkeypatch.setenv(
        "VESTRY_NEW_BENCH_JOURNAL_DSN", "postgresql://new:secret@rag/vestry"
    )
    public = sanitized_run_manifest(
        manifest,
        cases,
        manifest_bytes=manifest_path.read_bytes(),
        cases_bytes=cases_path.read_bytes(),
    )
    serialized = json.dumps(public, ensure_ascii=False)
    assert "super-secret" not in serialized
    assert "postgresql://" not in serialized
    assert "请用两句话" not in serialized
    assert public["cases"][0]["steps"][0]["query_sha256"]


def test_manifest_rejects_divergent_database_fixture_hash(tmp_path: Path) -> None:
    raw = json.loads((HERE / "live_manifest.example.json").read_text())
    raw["environment"]["new_database_snapshot_sha256"] = "0" * 64
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(raw))

    with pytest.raises(ConfigError, match="database snapshot hashes"):
        SuiteManifest.load(path)
