from __future__ import annotations

from vestry.runtime.ordered_rollout import OrderedRollout, WorkUpdatePolicy


def test_when_missing_suppresses_fallback_after_commentary() -> None:
    rollout = OrderedRollout(run_id="run-1")

    rollout.note_commentary(provider_turn=0, text="I will check the ledger.")

    assert (
        rollout.begin_visible_tool_batch(
            provider_turn=0,
            call_ids=("call-1",),
        )
        is None
    )


def test_work_update_is_stable_idempotent_and_survives_restore() -> None:
    rollout = OrderedRollout(run_id="run-1")

    decision = rollout.begin_visible_tool_batch(
        provider_turn=2,
        call_ids=("call-1", "call-1", "call-2"),
    )

    assert decision is not None
    assert decision.item_id == "run-1:work:provider-turn:2"
    assert decision.related_call_ids == ("call-1", "call-2")
    assert (
        rollout.begin_visible_tool_batch(
            provider_turn=2,
            call_ids=("call-1", "call-2"),
        )
        is None
    )

    restored = OrderedRollout.restore(rollout.snapshot())
    assert (
        restored.begin_visible_tool_batch(
            provider_turn=2,
            call_ids=("call-1", "call-2"),
        )
        is None
    )


def test_always_policy_emits_even_when_commentary_exists() -> None:
    rollout = OrderedRollout(
        run_id="run-1",
        work_update_policy=WorkUpdatePolicy(
            mode="always_before_visible_batch",
        ),
    )
    rollout.note_commentary(provider_turn=0, text="Checking now.")

    assert (
        rollout.begin_visible_tool_batch(
            provider_turn=0,
            call_ids=("call-1",),
        )
        is not None
    )


def test_off_policy_and_empty_batches_emit_nothing() -> None:
    disabled = OrderedRollout(
        run_id="run-1",
        work_update_policy=WorkUpdatePolicy(mode="off"),
    )

    assert (
        disabled.begin_visible_tool_batch(
            provider_turn=0,
            call_ids=("call-1",),
        )
        is None
    )
    assert (
        OrderedRollout(run_id="run-2").begin_visible_tool_batch(
            provider_turn=0,
            call_ids=(),
        )
        is None
    )
