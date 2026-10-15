"""One business generation, one canonical compilation; no citation selector."""

from decimal import Decimal

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import _FakeResponsesClient
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
)
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeCompleted,
    RuntimeTextDelta,
)
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.transcript_items import response_item_from_message


def _snapshot():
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
    return run.freeze()


def _stream(text, response_id, phase=None):
    return [
        *assistant_message_events(text, item_id=f"{response_id}-item", phase=phase),
        ResponseCompleted(response_id=response_id, usage={"output_tokens": 10}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
@pytest.mark.parametrize(
    "draft",
    [
        "Expense: [100 HKD](value:v1).",
        "Expense: 100 HKD.",
        "Expense: [101 HKD](value:v1).",
    ],
)
async def test_answer_requires_only_business_request_even_with_uncovered_values(
    phase, draft
):
    client = _FakeResponsesClient(streams=[_stream(draft, "draft", phase)])
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test", input="Explain."
        )
    ]
    assert len(client.create_calls) == 1
    assert next(e.text for e in events if isinstance(e, RuntimeTextDelta)) == draft
    terminal = [e for e in events if isinstance(e, RuntimeCompleted)]
    assert len(terminal) == 1
    assert terminal[0].usage["output_tokens"] == 10
    assert terminal[0].final_response_identity["item_id"] == "draft-item"


@pytest.mark.asyncio
async def test_retired_selector_checkpoint_resumes_draft_without_provider_request():
    draft = response_item_from_message(
        role="assistant",
        content="Expense: [100 HKD](value:v1).",
        run_id="r",
        response_id="business",
        phase="final_answer",
        item_id="business-item",
        output_index=0,
        provider_turn=0,
    )
    state = ResponsesLoopState.create(answer_draft=draft, turn_index=1)
    client = _FakeResponsesClient(streams=[])
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test",
            input=[],
            previous_response_id="business",
            resume_state=state.to_payload(),
        )
    ]
    assert not client.create_calls
    assert (
        next(e.text for e in events if isinstance(e, RuntimeTextDelta)) == draft.content
    )
    assert (
        next(
            e for e in events if isinstance(e, RuntimeCompleted)
        ).final_response_identity["item_id"]
        == draft.item_id
    )
