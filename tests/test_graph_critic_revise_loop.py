"""End-to-end test for the AI critic revise loop in the LangGraph topology.

Scenario:
1. Synthesis produces a draft answer (round 1).
2. Guardian (deterministic) passes.
3. AI critic flags it and requests revision.
4. Graph routes back to synthesis with critic_feedback present.
5. Synthesis produces a corrected answer (round 2).
6. Guardian passes again.
7. AI critic accepts → finalize → run completed.
"""

from __future__ import annotations

from typing import Any

import pytest

from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    PhaseEvent,
    RunCompletedEvent,
    VerificationEvent,
)


class _DummyClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **_: Any) -> dict[str, Any]:
        return {"label": "dummy"}


@pytest.mark.asyncio
async def test_ai_critic_revise_loop_runs_synthesis_twice_then_finalizes() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        CriticDirective,
        GraphNodeResult,
        ProviderName,
        VerificationRecord,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    synthesis_calls: list[dict[str, Any]] = []
    critic_calls: list[dict[str, Any]] = []

    async def _empty_node(_context):
        return GraphNodeResult()

    async def _synthesis(context):
        # Capture call number + critic feedback echoed in
        synthesis_calls.append(
            {
                "revise_count": context.revise_count,
                "critic_feedback": context.critic_feedback,
            }
        )
        if context.revise_count == 0:
            text = "Runway is 12,400 months."
        else:
            text = "Runway is 8.4 months (corrected per critic)."
        return GraphNodeResult(
            pending_answer_chunks=(text,),
            final_answer=AnswerPayload(format="markdown", text=text),
        )

    async def _guardian(_context):
        return GraphNodeResult(
            verification=VerificationRecord(
                verifier="guardian",
                status="passed",
                summary="No anomalies in deterministic check.",
                claims=(),
                issues=(),
            )
        )

    async def _ai_critic(context):
        critic_calls.append(
            {
                "revise_count": context.revise_count,
                "answer_text": context.final_answer.text if context.final_answer else None,
            }
        )
        if context.revise_count == 0:
            directive = CriticDirective(
                should_revise=True,
                feedback="Replace 12,400 with the verified 8.4 figure.",
                unsupported_numbers=("12,400",),
            )
            return GraphNodeResult(
                verification=VerificationRecord(
                    verifier="ai_critic",
                    status="flagged",
                    summary="AI critic requested revision.",
                    claims=(),
                    issues=(),
                ),
                critic_directive=directive.to_state(),
                revise_count=context.revise_count + 1,
                critic_feedback="Replace 12,400 with the verified 8.4 figure.",
            )
        directive = CriticDirective(should_revise=False, feedback="")
        return GraphNodeResult(
            verification=VerificationRecord(
                verifier="ai_critic",
                status="passed",
                summary="AI critic accepted the revised answer.",
                claims=(),
                issues=(),
            ),
            critic_directive=directive.to_state(),
            revise_count=context.revise_count,
        )

    # Stub critic node service exposing max_revisions for the router.
    class _StubAiCritic:
        max_revisions = 1

        async def __call__(self, context):
            return await _ai_critic(context)

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_guardian,
            ai_critic=_StubAiCritic(),
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_revise_loop",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
        )
    )

    # Synthesis ran twice; second call saw the critic's feedback string.
    assert len(synthesis_calls) == 2
    assert synthesis_calls[0]["revise_count"] == 0
    assert synthesis_calls[0]["critic_feedback"] in (None, "")
    assert synthesis_calls[1]["revise_count"] == 1
    assert "12,400" in (synthesis_calls[1]["critic_feedback"] or "")

    # Critic ran twice (once flagged, once passed).
    assert len(critic_calls) == 2

    # Final answer is the revised version, never the original draft.
    assert result.output is not None
    assert "8.4" in result.output.answer.text
    assert "12,400" not in result.output.answer.text

    # Phase history must include AI_CRITIC and have synthesis appearing twice.
    phase_events = [e for e in result.events if isinstance(e, PhaseEvent)]
    synthesis_started = [
        e for e in phase_events if e.phase == "synthesis" and e.status == "started"
    ]
    ai_critic_started = [
        e for e in phase_events if e.phase == "ai_critic" and e.status == "started"
    ]
    assert len(synthesis_started) == 2
    assert len(ai_critic_started) == 2

    # Two verification events from guardian + two from ai_critic.
    verif_events = [e for e in result.events if isinstance(e, VerificationEvent)]
    guardian_events = [e for e in verif_events if e.verifier == "guardian"]
    ai_critic_events = [e for e in verif_events if e.verifier == "ai_critic"]
    assert len(guardian_events) == 2
    assert len(ai_critic_events) == 2

    # AnswerDelta burst contains only the FINAL revised answer chunk(s),
    # not the rejected first draft. (Synthesis result on revision overwrites
    # pending_answer_chunks via state-update merge.)
    answer_deltas = [e for e in result.events if isinstance(e, AnswerDeltaEvent)]
    assert all("12,400" not in e.delta for e in answer_deltas)
    assert any("8.4" in e.delta for e in answer_deltas)

    # All AnswerDelta events come strictly before the final RunCompletedEvent.
    completed = next(e for e in result.events if isinstance(e, RunCompletedEvent))
    assert all(e.sequence < completed.sequence for e in answer_deltas)


@pytest.mark.asyncio
async def test_ai_critic_pass_skips_revision_and_finalizes_immediately() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        CriticDirective,
        GraphNodeResult,
        ProviderName,
        VerificationRecord,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    synthesis_calls: list[int] = []

    async def _empty_node(_context):
        return GraphNodeResult()

    async def _synthesis(context):
        synthesis_calls.append(context.revise_count)
        text = "Runway is 8.4 months."
        return GraphNodeResult(
            pending_answer_chunks=(text,),
            final_answer=AnswerPayload(format="markdown", text=text),
        )

    async def _guardian(_context):
        return GraphNodeResult(
            verification=VerificationRecord(
                verifier="guardian",
                status="passed",
                summary="OK",
                claims=(),
                issues=(),
            )
        )

    class _StubAiCritic:
        max_revisions = 1

        async def __call__(self, context):
            directive = CriticDirective(should_revise=False, feedback="")
            return GraphNodeResult(
                verification=VerificationRecord(
                    verifier="ai_critic",
                    status="passed",
                    summary="AI critic accepted the answer.",
                    claims=(),
                    issues=(),
                ),
                critic_directive=directive.to_state(),
                revise_count=context.revise_count,
            )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_guardian,
            ai_critic=_StubAiCritic(),
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_critic_pass",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
        )
    )

    assert synthesis_calls == [0]
    assert result.output is not None
    assert "8.4" in result.output.answer.text
