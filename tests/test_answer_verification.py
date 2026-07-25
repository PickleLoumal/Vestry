from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import (
    AttributionIssue,
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.execution import (
    AnswerVerifier,
    _answer_with_validation_issues,
    _is_fatal_attribution_issue,
    _retrieved_profile_quantity_evidence,
)
from vestry.runtime.loop.models import (
    AgentOutcome,
    TurnExecutionContext,
    TurnRequest,
)
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.retrieval.types import (
    RetrievalState,
    SelectedContext,
    SelectedContextItem,
)


class _Client:
    enabled = True

    async def create(self, **_kwargs: object) -> object:
        return {}

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


def _context(
    run_id: str,
    *,
    retrieval: RetrievalState | None = None,
) -> TurnExecutionContext:
    request = TurnRequest(
        run_id=run_id,
        query="Check the answer",
        provider=ProviderName.XAI,
        session_id="session-verification",
    )
    return TurnExecutionContext(
        request=request,
        provider=ResolvedProvider(
            name=ProviderName.XAI,
            model="grok-test",
            client=_Client(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
        emitter=RunEventEmitter(run_id=run_id),
        retrieval=retrieval,
    )


def test_validation_issue_merge_preserves_sentence_citation_links() -> None:
    attribution_run = AttributionRun.open(
        run_id="run-validation-issue-citations",
        session_id="session-verification",
    )
    handle = attribution_run.ingest_tool_result(
        call_id="call-validation-issue-citations",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Liquidity status",
                display_value="stable",
                source_revision="ledger-v1",
                locator="liquidity.status",
            ),
        ),
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Liquidity is stable.[cite:{handle.alias}]",
        evidence=attribution_run.freeze(),
    )
    issues = (
        AttributionIssue(
            code="SEMANTIC_CHECK_PENDING",
            severity="warning",
            message="Semantic support remains pending.",
        ),
    )

    updated = _answer_with_validation_issues(answer, issues)

    terminal_group_ids = {
        inline.citation_group_id
        for block in updated.document.blocks
        if block.type == "paragraph"
        for inline in block.inlines
        if inline.type == "terminal_citation"
    }
    assert terminal_group_ids == {
        group.citation_group_id for group in updated.attribution.citation_groups
    }
    assert updated.attribution.sentence_spans == answer.attribution.sentence_spans
    assert updated.attribution.issues == issues


def test_verification_taxonomy_keeps_only_integrity_errors_fatal() -> None:
    assert _is_fatal_attribution_issue(
        AttributionIssue(
            code="SOURCE_VALUE_HASH_MISMATCH",
            severity="error",
            message="Canonical source value changed.",
        )
    )
    assert not _is_fatal_attribution_issue(
        AttributionIssue(
            code="QUANTITY_UNIT_MISMATCH",
            severity="error",
            message="Display unit needs claim-local review.",
            evidence_id="evidence-1",
        )
    )
    assert not _is_fatal_attribution_issue(
        AttributionIssue(
            code="FORMULA_QUANTITY_IDENTITY_MISMATCH",
            severity="error",
            message="One derived claim has incompatible quantity identities.",
            evidence_id="evidence-formula",
        )
    )


def test_retrieved_profile_quantities_become_current_turn_evidence() -> None:
    retrieval = RetrievalState(
        selected_context=SelectedContext(
            query="project monthly spending",
            sources=("memory",),
            items=(
                SelectedContextItem(
                    item_id="dream-profile",
                    source="memory",
                    item_kind="dream_financial_profile",
                    title="Dream financial profile",
                    content="月度预算为 16,000 HKD, 目标储蓄率为 30%。",
                    provenance_id="prov-dream-profile",
                ),
            ),
        ),
        retrieved_item_count=1,
        selected_item_count=1,
    )
    context = _context("run-profile-quantity", retrieval=retrieval)

    profile_evidence = _retrieved_profile_quantity_evidence(context)

    assert len(profile_evidence) == 1
    provenance_id, drafts = profile_evidence[0]
    assert provenance_id == "prov-dream-profile"
    assert [draft.quantity.dimension for draft in drafts] == [
        "currency",
        "percentage",
    ]
    assert drafts[0].quantity.decimal_value == Decimal("16000")
    assert drafts[0].metadata["source_title"] == "Dream financial profile"


@pytest.mark.asyncio
async def test_answer_verifier_delivers_a_flagged_answer_without_emitting() -> None:
    context = _context("run-flagged-attribution")
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="Lydia appears in 4 recent transactions.",
        draft_visibility="user",
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == (
        "Lydia appears in 4 recent transactions."
    )
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY"
    }
    assert result.answer.attribution.issues[0].severity == "warning"
    assert result.answer.attribution.assessments[0].status == "unsupported"
    assert context.emitter.events == ()


@pytest.mark.asyncio
async def test_answer_verifier_binds_unique_qwen_style_budget_values() -> None:
    context = _context("run-qwen-budget-values")
    attribution_run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    attribution_run.ingest_tool_result(
        call_id="call-budget-analysis",
        tool_name="budget_execution_analysis",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="July budget",
                display_value="HKD 20,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="month.budget",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="July spending",
                display_value="HKD 21,634.26",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("21634.26"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="month.spent",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="July budget utilization",
                display_value="108.17%",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("108.17"),
                    dimension="percentage",
                    canonical_unit="percent",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="month.utilization",
            ),
        ),
    )
    agent = AgentOutcome(
        draft_markdown=(
            "本月预算 HKD 20,000.00, 已花 HKD 21,634.26, "
            "整体使用率 108.17%。"
        ),
        draft_visibility="user",
        attribution_snapshot=attribution_run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "passed"
    assert result.answer.document.plain_text == agent.draft_markdown
    assert result.record.checked_mention_count == 3
    assert len(result.answer.attribution.evidence) == 3
    assert not result.answer.attribution.issues
