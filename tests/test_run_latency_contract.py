from __future__ import annotations

from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.run_latency import RunLatencyRegistry
from vestry.runtime.session_actor import _record_persisted_latency_milestone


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
