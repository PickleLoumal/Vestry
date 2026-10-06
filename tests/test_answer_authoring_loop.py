"""Real compiler + durable loop contracts for one evidence-only binding pass."""

import asyncio
import json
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
from vestry.runtime.loop.execution import AnswerEvidenceBindings
from vestry.runtime.loop.model_loop import (
    LoopProgressPolicy,
    ModelToolLoop,
    RuntimeAssistantMessage,
    RuntimeAssistantMessageDelta,
    RuntimeAssistantMessageStart,
    RuntimeCompleted,
    RuntimeTextDelta,
)


def _binder():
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
    return AnswerEvidenceBindings(snapshot_provider=run.freeze)


def _stream(text, response_id, phase=None):
    return [
        *assistant_message_events(text, item_id=f"{response_id}-item", phase=phase),
        ResponseCompleted(response_id=response_id, usage={"output_tokens": 10}),
    ]


def _selection(binder, draft):
    return json.dumps(
        {
            k: ["v1"] * len(v.get("quantities", [None]))
            for k, v in binder._prepare(draft)[1].items()
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
async def test_one_binding_pass_preserves_answer_and_hides_binding_payload(phase):
    binder = _binder()
    draft = (
        "## Expenses\n\nExpense: [100.00 HKD](value:v1). "
        "Repeated expense: 100 HKD.\n\nKeep the reserve available."
    )
    reply = _selection(binder, draft)
    client = _FakeResponsesClient(
        streams=[_stream(draft, "draft", phase), _stream(reply, "binding", phase)]
    )
    events = [
        e
        async for e in ModelToolLoop(client=client).run(
            model="test", input="Explain.", answer_evidence_bindings=binder
        )
    ]
    final = next(e.text for e in events if isinstance(e, RuntimeTextDelta))
    assert binder.request(final) is None
    assert "Keep the reserve available." in final and "## Expenses" in final
    assert len(client.create_calls) == 2
    assert not client.create_calls[1]["tools"]
    previews = [e for e in events if isinstance(e, RuntimeAssistantMessageDelta)]
    assert "".join(e.text for e in previews) == draft
    assert {e.item_id for e in previews} == {"draft-item"}
    assert [
        e.item_id for e in events if isinstance(e, RuntimeAssistantMessageStart)
    ] == ["draft-item"]
    assert not any(
        isinstance(e, RuntimeAssistantMessage) and e.status == "retracted"
        for e in events
    )
    assert reply not in "".join(
        e.text for e in events if isinstance(e, RuntimeAssistantMessageDelta)
    )
    terminal = [e for e in events if isinstance(e, RuntimeCompleted)]
    assert len(terminal) == 1 and terminal[0].usage["output_tokens"] == 20
    assert terminal[0].final_response_identity["response_id"] == "draft"
    assert terminal[0].final_response_identity["item_id"] == "draft-item"


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
async def test_original_draft_streams_before_provider_done_and_binding(phase):
    binder = _binder()
    chunks = ["Expense: ", "100 HKD."]
    draft = "".join(chunks)
    visible = []
    revealed = asyncio.Event()

    class ObservedClient(_FakeResponsesClient):
        async def create(self, **kwargs):
            if self.create_calls:
                assert "".join(visible) == draft
                return await super().create(**kwargs)
            self.create_calls.append(kwargs)

            async def stream():
                for event in assistant_message_events(*chunks, phase=phase):
                    yield event
                await asyncio.wait_for(revealed.wait(), timeout=1)
                assert "".join(visible) == draft
                yield ResponseCompleted(response_id="draft", usage={})

            return stream()

    client = ObservedClient(streams=[_stream(_selection(binder, draft), "binding")])
    async for event in ModelToolLoop(client=client).run(
        model="test", input="Explain.", answer_evidence_bindings=binder
    ):
        if isinstance(event, RuntimeAssistantMessageDelta):
            visible.append(event.text)
            if "".join(visible) == draft:
                revealed.set()
    assert len(client.create_calls) == 2


@pytest.mark.asyncio
async def test_empty_binding_response_keeps_original_without_another_model_pass():
    binder = _binder()
    draft = "Expense: 100 HKD."
    client = _FakeResponsesClient(
        streams=[_stream(draft, "draft"), _stream("", "binding")]
    )
    events = [
        e
        async for e in ModelToolLoop(client=client).run(
            model="test", input="Explain.", answer_evidence_bindings=binder
        )
    ]
    assert len(client.create_calls) == 2
    assert next(e.text for e in events if isinstance(e, RuntimeTextDelta)) == draft
    assert (
        next(
            e for e in events if isinstance(e, RuntimeCompleted)
        ).final_response_identity["item_id"]
        == "draft-item"
    )


@pytest.mark.asyncio
async def test_binding_does_not_discard_answer_at_provider_turn_budget():
    draft = "Expense: 100 HKD."
    client = _FakeResponsesClient(streams=[_stream(draft, "draft")])
    events = [
        e
        async for e in ModelToolLoop(
            client=client, progress_policy=LoopProgressPolicy(max_provider_turns=1)
        ).run(model="test", input="Explain.", answer_evidence_bindings=_binder())
    ]
    assert len(client.create_calls) == 1
    assert next(e.text for e in events if isinstance(e, RuntimeTextDelta)) == draft


@pytest.mark.asyncio
async def test_steer_during_binding_retracts_original_preview_not_private_reply():
    from vestry.runtime.loop.models import PendingTurnInput

    binder = _binder()
    draft = "Expense: 100 HKD."
    corrected = "Updated expense: [100 HKD](value:v1)."
    client = _FakeResponsesClient(
        streams=[
            _stream(draft, "draft"),
            _stream(_selection(binder, draft), "binding"),
            _stream(corrected, "steered"),
        ]
    )
    drains = 0

    async def steer():
        nonlocal drains
        drains += 1
        return (
            (
                PendingTurnInput(
                    client_user_message_id="steer-1",
                    input=({"type": "text", "text": "Update the scope."},),
                ),
            )
            if drains == 2
            else ()
        )

    events = [
        e
        async for e in ModelToolLoop(client=client).run(
            model="test",
            input="Explain.",
            answer_evidence_bindings=binder,
            pending_input_source=steer,
        )
    ]
    assert [
        (e.item_id, e.text)
        for e in events
        if isinstance(e, RuntimeAssistantMessage) and e.status == "retracted"
    ] == [("draft-item", draft)]
    assert next(e.text for e in events if isinstance(e, RuntimeTextDelta)) == corrected


@pytest.mark.asyncio
async def test_binding_frontier_resume_keeps_original_answer():
    binder = _binder()
    draft = "Expense: 100 HKD."
    checkpoints = []

    async def checkpoint(state):
        checkpoints.append(state)
        raise InterruptedError("restart")

    with pytest.raises(InterruptedError):
        async for _ in ModelToolLoop(
            client=_FakeResponsesClient(streams=[_stream(draft, "draft")])
        ).run(
            model="test",
            input="Explain",
            answer_evidence_bindings=binder,
            frontier_checkpoint_sink=checkpoint,
        ):
            pass
    state = checkpoints[0]
    assert state.loop_state.answer_draft.content == draft
    client = _FakeResponsesClient(
        streams=[_stream(_selection(binder, draft), "binding")]
    )
    events = [
        e
        async for e in ModelToolLoop(client=client).run(
            model="test",
            input=state.next_input,
            previous_response_id=state.previous_response_id,
            continuation_state=state.continuation_state,
            resume_state=state.loop_state.to_payload(),
            answer_evidence_bindings=binder,
        )
    ]
    assert len(client.create_calls) == 1
    final = next(e.text for e in events if isinstance(e, RuntimeTextDelta))
    assert binder.request(final) is None
    assert "Expense:" in final


@pytest.mark.parametrize("reply", ["not JSON", "[]", '{"unknown":["v1"]}', "{}"])
def test_invalid_binding_cannot_replace_or_remove_claims(reply):
    binder = _binder()
    draft = "Expense: 101 HKD."
    result = binder.apply(draft, reply)
    assert "101 HKD" in result
    assert binder.request(result) is not None


def test_bad_reference_does_not_discard_valid_bindings():
    binder = _binder()
    draft = "Expense: 100 HKD. Other amount: 101 HKD."
    targets = list(binder._prepare(draft)[1])
    result = binder.apply(draft, json.dumps({targets[0]: ["v1"], targets[1]: ["v999"]}))
    assert "value:v1" in result and "101 HKD" in result
    assert binder.request(result) is not None


def test_bad_reference_in_same_leaf_does_not_discard_valid_binding():
    binder = _binder()
    draft = "Expense: 100 HKD or 101 HKD."
    target = next(iter(binder._prepare(draft)[1]))
    result = binder.apply(draft, json.dumps({target: ["v1", "v999"]}))
    assert "[100 HKD](value:v1) or 101 HKD" in result


def test_empty_selection_preserves_tables_and_structured_refs():
    binder = _binder()
    draft = (
        "| Service | Amount |\n| --- | --- |\n| A | 100 HKD |\n\n"
        "[proposal:p1]\n\n[artifact:a1]"
    )
    result = binder.apply(draft, "{}")
    assert "Service" in result and "100 HKD" in result
    assert "[proposal:p1]" in result and "[artifact:a1]" in result


@pytest.mark.parametrize(
    "draft", ["Expense: **100 HKD**.", "**100 HKD** is the expense."]
)
def test_binding_at_bold_leaf_boundary_has_no_empty_marked_nodes(draft):
    binder = _binder()
    result = binder.apply(draft, _selection(binder, draft))
    assert "****" not in result
    assert "**[100 HKD](value:v1)**" in result
    assert binder.request(result) is None


def test_binding_preserves_emphasis_across_text_and_evidence():
    binder = _binder()
    draft = "**Monthly expense is 100 HKD and remains unchanged.**"
    result = binder.apply(draft, _selection(binder, draft))
    assert "**Monthly expense is [100 HKD](value:v1) and remains unchanged.**" in result
    assert "****" not in result


def test_all_null_bindings_leave_original_markdown_untouched():
    binder = _binder()
    draft = "**Monthly expense** is 101 HKD."
    response = {
        key: [None] * len(v.get("quantities", [None]))
        for key, v in binder._prepare(draft)[1].items()
    }
    assert binder.apply(draft, json.dumps(response)) == draft


@pytest.mark.asyncio
async def test_binding_service_error_keeps_nonblank_answer_for_final_verifier():
    binder = _binder()
    draft = "Expense: 100 HKD."

    class FailingBinderClient(_FakeResponsesClient):
        async def create(self, **kwargs):
            if self.create_calls:
                raise ValueError("binding service unavailable")
            return await super().create(**kwargs)

    client = FailingBinderClient(streams=[_stream(draft, "draft")])
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test", input="Explain.", answer_evidence_bindings=binder
        )
    ]
    assert next(e.text for e in events if isinstance(e, RuntimeTextDelta)) == draft
    final = next(e for e in events if isinstance(e, RuntimeCompleted))
    assert final.final_response_identity["response_id"] == "draft"
    assert binder.request(draft) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
async def test_public_runtime_keeps_final_draft_private_while_binding_is_pending(phase):
    from types import SimpleNamespace

    from tests.test_loop_execution import _execution_context
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.execution import _RuntimeEventCollector

    binder = _binder()
    draft = "Expense: 100 HKD."
    binding_started = asyncio.Event()
    release_binding = asyncio.Event()

    class WaitingClient(_FakeResponsesClient):
        async def create(self, **kwargs):
            if self.create_calls:
                binding_started.set()
                await release_binding.wait()
            return await super().create(**kwargs)

    client = WaitingClient(
        streams=[
            _stream(draft, "draft", phase),
            _stream(_selection(binder, draft), "binding", phase),
        ]
    )
    context = _execution_context()
    collector = _RuntimeEventCollector(
        context=context,
        activity=SimpleNamespace(work=lambda *_args, **_kwargs: None),
        attribution_run=AttributionRun.open(
            run_id=context.request.run_id, session_id=context.request.session_id
        ),
        source_snapshot_tasks={},
        mission_planning_gate=None,
        tool_runtime_state=ToolRuntimeState(),
    )
    task = asyncio.create_task(
        collector.collect(
            ModelToolLoop(client=client).run(
                model="test", input="Explain.", answer_evidence_bindings=binder
            ),
            recommended_skill_ids=(),
        )
    )
    try:
        await asyncio.wait_for(binding_started.wait(), timeout=2)
        assert not task.done()
        assert not any(
            getattr(e, "phase", None) == "final_answer" for e in context.emitter.events
        )
        assert not any(e.event == "answer_document" for e in context.emitter.events)
        release_binding.set()
        result = await asyncio.wait_for(task, timeout=2)
        assert binder.request(result.draft_markdown) is None
        assert result.final_response_identity["item_id"] == "draft-item"
        assert not any(
            getattr(e, "phase", None) == "final_answer" for e in context.emitter.events
        )
    finally:
        release_binding.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
