from __future__ import annotations

import pytest

from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.run_latency import RunLatencyRegistry
from vestry.runtime.session_actor import _record_persisted_latency_milestone


def test_latency_trace_can_be_abandoned_without_entering_completed_samples() -> None:
    registry = RunLatencyRegistry(clock_ns=lambda: 10)
    registry.start("run-abandoned", milestone="ws_received", reason="admission_failed")

    assert registry.abandon("run-abandoned", reason="admission_failed")
    assert not registry.abandon("run-abandoned", reason="duplicate_cleanup")
    with pytest.raises(KeyError):
        registry.snapshot("run-abandoned")
    assert registry.percentiles() == {}


def test_latency_registry_evicts_the_oldest_active_trace_at_capacity() -> None:
    now_ns = 0
    registry = RunLatencyRegistry(
        clock_ns=lambda: now_ns,
        max_active_runs=2,
    )

    registry.start("run-1")
    now_ns = 1
    registry.start("run-2")
    now_ns = 2
    registry.start("run-3")

    with pytest.raises(KeyError):
        registry.snapshot("run-1")
    assert registry.snapshot("run-2").run_id == "run-2"
    assert registry.snapshot("run-3").run_id == "run-3"
    assert registry.percentiles() == {}


def test_latency_registry_prunes_expired_active_traces_on_new_admission() -> None:
    now_ns = 0
    registry = RunLatencyRegistry(
        clock_ns=lambda: now_ns,
        active_ttl_seconds=30,
    )
    registry.start("run-expired")

    now_ns = 31_000_000_000
    registry.start("run-current")

    with pytest.raises(KeyError):
        registry.snapshot("run-expired")
    assert registry.snapshot("run-current").run_id == "run-current"
    assert registry.percentiles() == {}


def test_latency_contract_records_first_marks_and_p50_p90() -> None:
    registry = RunLatencyRegistry(clock_ns=lambda: 0, max_completed_runs=20)

    for index, final_ms in enumerate((100, 200, 300, 400, 500), start=1):
        run_id = f"run-{index}"
        registry.start(run_id, at_ns=1_000_000_000, provider="glm", model="glm-5.2")
        registry.mark(run_id, "first_provider_byte", at_ns=1_010_000_000)
        registry.mark(run_id, "first_provider_byte", at_ns=1_999_000_000)
        registry.mark(
            run_id, "final_answer", at_ns=1_000_000_000 + final_ms * 1_000_000
        )
        registry.complete(run_id)

    report = registry.percentiles()

    assert report["first_provider_byte"] == {
        "count": 5,
        "p50_ms": 10.0,
        "p90_ms": 10.0,
    }
    assert report["final_answer"] == {
        "count": 5,
        "p50_ms": 300.0,
        "p90_ms": 460.0,
    }
    assert registry.stage_percentiles()["run_started->first_provider_byte"] == {
        "count": 5,
        "p50_ms": 10.0,
        "p90_ms": 10.0,
    }


def test_latency_contract_tracks_server_pipeline_and_client_paint_separately() -> None:
    registry = RunLatencyRegistry(clock_ns=lambda: 0)

    registry.start(
        "run",
        milestone="ws_received",
        at_ns=1_000_000_000,
        client_turn_id="turn-1",
    )
    registry.start("run", milestone="run_started", at_ns=1_005_000_000)
    registry.mark("run", "first_text_delta", at_ns=1_125_000_000)
    registry.mark("run", "agent_message_broadcast", at_ns=1_127_000_000)

    assert registry.observe_elapsed(
        "run",
        "browser_first_agent_message_paint",
        elapsed_ms=155.25,
    )
    assert not registry.observe_elapsed(
        "run",
        "browser_first_agent_message_paint",
        elapsed_ms=999.0,
    )

    snapshot = registry.snapshot("run")
    assert snapshot.elapsed_ms() == {
        "ws_received": 0.0,
        "run_started": 5.0,
        "first_text_delta": 125.0,
        "agent_message_broadcast": 127.0,
        "browser_first_agent_message_paint": 155.25,
    }


def test_browser_paint_observation_can_arrive_just_after_run_completion() -> None:
    registry = RunLatencyRegistry(clock_ns=lambda: 0)
    registry.start(
        "run",
        milestone="ws_received",
        at_ns=1_000_000_000,
        client_turn_id="turn-1",
    )
    registry.mark("run", "final_answer", at_ns=1_100_000_000)
    registry.complete("run")

    assert not registry.observe_elapsed(
        "run",
        "browser_first_agent_message_paint",
        elapsed_ms=120,
        required_attributes={"client_turn_id": "another-turn"},
    )
    assert registry.observe_elapsed(
        "run",
        "browser_first_agent_message_paint",
        elapsed_ms=120,
        required_attributes={"client_turn_id": "turn-1"},
    )
    assert registry.percentiles()["browser_first_agent_message_paint"] == {
        "count": 1,
        "p50_ms": 120.0,
        "p90_ms": 120.0,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize(
    "observer,thread_id,client_message_id,accepted",
    [
        ("user-1", "thread-1", "turn-1", True),
        ("user-2", "thread-1", "turn-1", False),
        ("user-1", "thread-2", "turn-1", False),
        ("user-1", "thread-1", "other-message", False),
    ],
)
async def test_ws_browser_paint_observation_bypasses_the_session_actor(
    monkeypatch, completed, observer, thread_id, client_message_id, accepted
) -> None:
    from vestry.presentation.routers.agents import _execute_ws_request
    from vestry.presentation.schemas.ws import LatencyObservationRequestModel

    registry = RunLatencyRegistry(clock_ns=lambda: 0)
    registry.start(
        "run",
        milestone="ws_received",
        client_user_message_id="turn-1",
        user_id="user-1",
        session_id="thread-1",
    )
    if completed:
        registry.complete("run")
    monkeypatch.setattr(
        "vestry.runtime.run_latency.run_latency_registry",
        registry,
    )

    class _ActorHandle:
        def submit(self, _op) -> None:
            raise AssertionError("latency telemetry must not enter the turn queue")

    await _execute_ws_request(
        _ActorHandle(),
        LatencyObservationRequestModel(
            id="latency-1",
            method="vestry/latencyObservation",
            params={
                "runId": "run",
                "clientTurnId": client_message_id,
                "milestone": "browser_first_agent_message_paint",
                "elapsedMs": 87.5,
            },
        ),
        actor=observer,
        thread_id=thread_id,
    )

    if not completed:
        registry.complete("run")
    observation = registry.percentiles().get("browser_first_agent_message_paint")
    assert observation == (
        {"count": 1, "p50_ms": 87.5, "p90_ms": 87.5} if accepted else None
    )


def test_commentary_after_result_is_not_recorded_before_visible_result() -> None:
    registry = RunLatencyRegistry(clock_ns=lambda: 0)
    registry.start("run", at_ns=0)

    registry.mark_commentary_after_result("run", at_ns=10)
    assert "first_commentary_after_result" not in registry.snapshot("run").marks_ns

    registry.mark("run", "first_visible_result", at_ns=20)
    registry.mark_commentary_after_result("run", at_ns=30)
    assert registry.snapshot("run").marks_ns["first_commentary_after_result"] == 30


def test_persisted_complete_commentary_marks_post_result_milestone(monkeypatch) -> None:
    registry = RunLatencyRegistry(clock_ns=lambda: 0)
    monkeypatch.setattr(
        "vestry.runtime.session_actor.run_latency_registry",
        registry,
    )
    registry.start("run", at_ns=0)
    registry.mark("run", "first_visible_result", at_ns=10)

    _record_persisted_latency_milestone(
        ChatRunEventRecord(
            global_seq=1,
            run_id="run",
            session_id="session",
            user_id="user",
            seq=1,
            item_kind="runtime_event",
            event={
                "event": "assistant_message",
                "phase": "commentary",
                "text": "The account lookup completed.",
            },
        )
    )

    assert "first_commentary_after_result" in registry.snapshot("run").marks_ns
