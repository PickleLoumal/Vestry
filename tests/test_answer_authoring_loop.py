"""Compiler feedback uses the existing durable provider loop and final verifier."""

from decimal import Decimal
from functools import partial

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import _FakeResponsesClient
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
)
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.runtime.loop.execution import _answer_authoring_feedback
from vestry.runtime.loop.model_loop import (
    LoopProgressPolicy,
    ModelToolLoop,
    RuntimeAssistantMessage,
    RuntimeCompleted,
    RuntimeTextDelta,
)


def _feedback():
    run = AttributionRun.open(run_id="author-run", session_id="author-session")
    run.ingest_tool_result(
        call_id="ledger-read",
        tool_name="ledger",
        drafts=observations_to_evidence(
            (
                EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label="Expense",
                    display_value="100.00 HKD",
                    numeric_value=Decimal("100"),
                    currency="HKD",
                    unit="currency",
                    locator="expense",
                ),
            ),
            source_revision="ledger-source",
        ),
    )
    return partial(_answer_authoring_feedback, snapshot_provider=run.freeze)


def _stream(text, response_id):
    return [
        *assistant_message_events(text),
        ResponseCompleted(response_id=response_id, usage={"output_tokens": 10}),
    ]


@pytest.mark.asyncio
async def test_source_quantity_is_repaired_before_one_final_answer():
    feedback = _feedback()
    draft = "Expense: [100.00 HKD](value:v1). Repeated expense: 100 HKD."
    corrected = (
        "Expense: [100.00 HKD](value:v1). Repeated expense: [100.00 HKD](value:v1)."
    )
    client = _FakeResponsesClient(
        streams=[_stream(draft, "draft"), _stream(corrected, "final")]
    )
    checkpoints = []
    compaction_frontiers = []

    async def checkpoint(state):
        checkpoints.append(state)

    async def consider_compaction(state):
        compaction_frontiers.append(state)
        return None

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test",
            input=[{"role": "user", "content": "Explain the expense."}],
            answer_authoring_feedback=feedback,
            frontier_checkpoint_sink=checkpoint,
            frontier_compactor=consider_compaction,
        )
    ]
    assert len(client.create_calls) == 2
    diagnostic = client.create_calls[1]["input"][0]["content"]
    assert "BARE_QUANTITY" in diagnostic and "Repeated expense: 100 HKD." in diagnostic
    assert "runtime_answer_authoring" in diagnostic
    assert feedback(corrected) is None
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [corrected]
    assert [
        e.text
        for e in events
        if isinstance(e, RuntimeAssistantMessage) and e.status == "retracted"
    ] == [draft]
    terminal = [e for e in events if isinstance(e, RuntimeCompleted)]
    assert len(terminal) == 1 and terminal[0].usage["output_tokens"] == 20
    assert terminal[0].final_response_identity["response_id"] == "final"
    assert len(checkpoints) == 1
    assert len(compaction_frontiers) == 1
    assert "runtime_answer_authoring" in str(compaction_frontiers[0].next_input)
    assert checkpoints[0].loop_state.executed_tool_call_count == 0
    assert any(
        key.startswith("answer:")
        for key in checkpoints[0].loop_state.seen_frontier_fingerprints
    )


@pytest.mark.asyncio
async def test_feedback_frontier_resume_does_not_repeat_same_repair():
    feedback = _feedback()
    draft = "Expense: 100 HKD."
    checkpoints = []

    async def interrupted(state):
        checkpoints.append(state)
        raise InterruptedError("worker stopped after checkpoint")

    with pytest.raises(InterruptedError):
        async for _ in ModelToolLoop(
            client=_FakeResponsesClient(streams=[_stream(draft, "draft")])
        ).run(
            model="test",
            input=[{"role": "user", "content": "Explain."}],
            answer_authoring_feedback=feedback,
            frontier_checkpoint_sink=interrupted,
        ):
            pass
    checkpoint = checkpoints[0]
    client = _FakeResponsesClient(streams=[_stream(draft, "still-unbound")])
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test",
            input=checkpoint.next_input,
            previous_response_id=checkpoint.previous_response_id,
            continuation_state=checkpoint.continuation_state,
            resume_state=checkpoint.loop_state.to_payload(),
            answer_authoring_feedback=feedback,
        )
    ]
    assert len(client.create_calls) == 1
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [draft]
    # Fail-soft exhaustion preserves the draft and its explicit warning; it does
    # not silently bind it or hang the run after a worker restart.
    assert "BARE_QUANTITY" in feedback(draft)


@pytest.mark.asyncio
async def test_different_authoring_errors_share_existing_progress_bound():
    client = _FakeResponsesClient(
        streams=[_stream(f"Expense: {n} HKD.", f"draft-{n}") for n in (100, 200, 300)]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client, progress_policy=LoopProgressPolicy(max_repeated_frontiers=2)
        ).run(model="test", input="Explain.", answer_authoring_feedback=_feedback())
    ]
    assert len(client.create_calls) == 3
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [
        "Expense: 300 HKD."
    ]


def test_diagnostics_do_not_guess_equal_numbers_or_mask_unit_conflicts():
    feedback = _feedback()
    assert "BARE_QUANTITY" in feedback("Income: 100 HKD.")
    assert "VALUE_LABEL_MISMATCH" in feedback("Expense: [100 USD](value:v1).")
    assert feedback("Expense: [100.00 HKD](value:v1).") is None
    assert feedback("Hello!") is None
