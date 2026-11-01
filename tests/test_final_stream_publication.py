"""Public-stream timing and final attribution parity, without a real provider."""

import asyncio
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.responses import assistant_message_events
from tests.test_loop_execution import _execution_context
from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.agents.guardian.agent import GuardianAgent
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
)
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.loop.execution import AnswerVerifier, _RuntimeEventCollector
from vestry.runtime.loop.model_loop import ModelToolLoop
from vestry.runtime.loop.models import AgentOutcome


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
@pytest.mark.parametrize(
    "body",
    [
        "The expense is [100 HKD](value:v1). Keep the reserve available.",
        "The expense is [999 HKD](value:v1). Keep the reserve available.",
        "The expense is 999 HKD. Keep the reserve available.",
        "The expense is [value:v99]. Keep the reserve available.",
    ],
)
async def test_final_stays_private_until_verification_and_attribution_is_unchanged(
    phase, body
):
    context = _execution_context()
    run = AttributionRun.open(
        run_id=context.request.run_id, session_id=context.request.session_id
    )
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

    class GatedClient(_FakeResponsesClient):
        async def create(self, **kwargs):
            self.create_calls.append(kwargs)

            async def stream():
                events = assistant_message_events(
                    "The expense is ",
                    body[len("The expense is ") :],
                    item_id="answer",
                    phase=phase,
                )
                # The provider has not produced its remainder or terminal yet.
                yield events[0]
                yield events[1]
                assert not any(
                    e.event in {"verification", "answer_document", "run_completed"}
                    for e in context.emitter.events
                )
                for event in events[2:]:
                    yield event
                yield ResponseCompleted(response_id="response", usage={})

            return stream()

    @_runtime_tool_handler
    async def unused(_arguments):
        raise AssertionError("This answer must not execute a tool")

    collector = _RuntimeEventCollector(
        context=context,
        activity=SimpleNamespace(work=lambda *_a, **_k: None),
        attribution_run=run,
        source_snapshot_tasks={},
        mission_planning_gate=None,
        tool_runtime_state=ToolRuntimeState(),
    )
    result = await collector.collect(
        ModelToolLoop(
            client=GatedClient(streams=[]),
            tool_registry=_tool_snapshot({"read_data": unused}),
        ).run(model="test", input="Explain.", metadata={"provider": "deepseek"}),
        recommended_skill_ids=(),
    )
    assert result.draft_markdown == body
    assert result.final_response_identity["item_id"] == "answer"
    public = "".join(
        e.delta for e in context.emitter.events if e.event == "assistant_message_delta"
    )
    assert public == ""
    starts = [
        e for e in context.emitter.events if e.event == "assistant_message_started"
    ]
    assert len(starts) == 1 and starts[0].item_id == "answer"
    assert starts[0].phase == phase

    # The streaming presentation cannot alter the raw draft, source frontier,
    # issues, IDs or final graph. Compare against the unchanged direct seal.
    verifier = AnswerVerifier(guardian_agent=GuardianAgent())
    arguments = {
        "draft_visibility": "user",
        "attribution_snapshot": run.freeze(),
        "final_response_identity": result.final_response_identity,
    }
    streamed = await verifier(
        context, AgentOutcome(draft_markdown=result.draft_markdown, **arguments)
    )
    direct = await verifier(context, AgentOutcome(draft_markdown=body, **arguments))
    assert streamed == direct
    if "999 HKD" in body or "v99" in body:
        assert streamed.record.status == "flagged"


@pytest.mark.asyncio
async def test_verification_leaves_actor_responsive_and_cancellation_does_not_publish():
    context = _execution_context()
    entered = asyncio.Event()
    release = threading.Event()
    finished = threading.Event()
    loop = asyncio.get_running_loop()

    class PausedGuardian(GuardianAgent):
        def validate(self, answer, *, on_progress=None):
            loop.call_soon_threadsafe(entered.set)
            try:
                assert release.wait(5), "actor could not process verification start"
                return super().validate(answer, on_progress=on_progress)
            finally:
                finished.set()

    snapshot = AttributionRun.open(
        run_id=context.request.run_id, session_id=context.request.session_id
    ).freeze()
    task = asyncio.create_task(
        AnswerVerifier(guardian_agent=PausedGuardian())(
            context,
            AgentOutcome(
                draft_markdown="Hello.",
                attribution_snapshot=snapshot,
                draft_visibility="user",
                final_response_identity={
                    "response_id": "response",
                    "item_id": "answer",
                    "output_index": 0,
                    "provider_turn": 1,
                    "phase": "final_answer",
                },
            ),
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
        assert await asyncio.to_thread(finished.wait, 5)
    assert not any(
        event.event in {"answer_document", "run_completed"}
        for event in context.emitter.events
    )
