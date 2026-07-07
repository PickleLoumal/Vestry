from __future__ import annotations

import pytest

from vestry.agents.guardian.verification import VerificationMap
from vestry.presentation.schemas.streaming import FactRow
from vestry.runtime import AnswerPayload, VerifiedClaim


def _resolved_provider():
    from vestry.orchestrator.langgraph.types import (
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    return ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=type("_Client", (), {"enabled": True})(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )


def _graph_context(*, answer_text: str, facts: tuple[FactRow, ...]):
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderName,
    )

    request = GraphRunRequest(
        run_id="run_verify_node",
        query="How much runway remains?",
        provider=ProviderName.XAI,
    )
    return GraphNodeContext(
        request=request,
        provider=_resolved_provider(),
        phase=GraphPhase.VERIFICATION,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.VERIFICATION,
        phase_history=(
            GraphPhase.BOOTSTRAP,
            GraphPhase.PLANNING,
            GraphPhase.RETRIEVAL,
            GraphPhase.TOOL_EXECUTION,
            GraphPhase.SYNTHESIS,
            GraphPhase.VERIFICATION,
        ),
        events=(),
        context={},
        provenance=(),
        evidence=(),
        artifacts=(),
        answer_chunks=(answer_text,),
        final_answer=AnswerPayload(format="markdown", text=answer_text),
        usage=None,
        output=None,
        error=None,
        collected_facts=facts,
        verified_claims=(),
    )


@pytest.mark.asyncio
async def test_verification_node_service_runs_guardian_fact_verification() -> None:
    from vestry.orchestrator.langgraph.nodes import VerificationNodeService

    fact = FactRow(
        id="q_001",
        source="calc",
        kind="metric",
        label="Runway",
        numeric_value=8.4,
        display_value="8.4 months",
        unit="months",
        currency=None,
        query_timestamp="2026-03-30T00:00:00Z",
        tool_name="quant_deep_scan",
        api_endpoint="quant://deep_scan",
        field_path="metrics.survival_runway.months",
        raw_fields=["metrics.survival_runway.months"],
        url=None,
        calculation_method="cash balance / monthly burn",
        confidence=1.0,
        fact_scope="user_financial",
        group="summary",
        display_order=1,
    )
    verified_claim = VerifiedClaim(
        fact_id="q_001",
        label="Runway",
        source="calc",
        display_value="8.4 months",
        numeric_value=8.4,
        unit="months",
        match_type="exact",
        confidence=1.0,
        tooltip="Source: Calc | 8.4 months",
    )

    class _Guardian:
        async def verify_facts(self, answer_text: str, facts):
            assert answer_text == "Runway remains {{FACT:q_001}}."
            assert [fact.id for fact in facts] == ["q_001"]
            return VerificationMap(claims=[verified_claim], issues=[])

    service = VerificationNodeService(guardian_agent=_Guardian())
    context = _graph_context(
        answer_text="Runway remains {{FACT:q_001}}.",
        facts=(fact,),
    )

    result = await service(context)

    assert [claim.fact_id for claim in result.verified_claims] == ["q_001"]
    assert result.verification is not None
    assert result.verification.status == "passed"
    assert result.verification.summary == "Running deterministic verification"
    assert [claim.fact_id for claim in result.verification.claims] == ["q_001"]


@pytest.mark.asyncio
async def test_uncited_fact_backed_number_flags_without_blocking() -> None:
    """Bug 1 routing-unchanged: an uncited fact-backed number is flagged, not
    failed. The Guardian warning maps to `flagged` status (never `failed`), so
    the node does not block finalize or trigger a synthesis revise. The AI
    critic — the only node that can route back to synthesis — stays default-off.
    """
    from vestry.agents.guardian.agent import GuardianAgent
    from vestry.orchestrator.langgraph.nodes import VerificationNodeService

    fact = FactRow(
        id="q_001",
        source="calc",
        kind="metric",
        label="Runway",
        numeric_value=8.4,
        display_value="8.4 months",
        unit="months",
        currency=None,
        query_timestamp="2026-03-30T00:00:00Z",
        tool_name="quant_deep_scan",
        api_endpoint="quant://deep_scan",
        field_path="metrics.survival_runway.months",
        raw_fields=["metrics.survival_runway.months"],
        url=None,
        calculation_method="cash balance / monthly burn",
        confidence=1.0,
        fact_scope="user_financial",
        group="summary",
        display_order=1,
    )

    # Real Guardian: bare "8.4 months" matches the fact but carries no citation.
    service = VerificationNodeService(guardian_agent=GuardianAgent())
    context = _graph_context(
        answer_text="Runway remains 8.4 months after the adjustment.",
        facts=(fact,),
    )

    result = await service(context)

    assert result.verification is not None
    # warning -> flagged, NOT failed (so finalize is never blocked).
    assert result.verification.status == "flagged"
    assert result.verification.summary == "Running deterministic verification"
    # The matched claim is still recorded; the number is attributable.
    assert [claim.fact_id for claim in result.verified_claims] == ["q_001"]
    assert any(
        issue.severity == "warning" and "without citation" in issue.message.lower()
        for issue in result.verification.issues
    )
