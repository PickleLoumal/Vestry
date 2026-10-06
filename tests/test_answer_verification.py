from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor, AttributionContractError
from vestry.attribution.contracts import (
    AttributionIssue,
    CanonicalQuantity,
    DecimalExpressionDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.validation import AttributionValidationReport
from vestry.automation.publication import AutomationFinalizationDraft
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.execution import (
    AnswerVerifier,
    _answer_authoring_feedback,
    _answer_with_validation_issues,
)
from vestry.runtime.loop.models import (
    AgentOutcome,
    ToolCallRecord,
    TurnExecutionContext,
    TurnRequest,
)
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderClientProtocol,
    ProviderName,
    ResolvedProvider,
)


class _Client:
    enabled = True

    async def create(self, **_kwargs: object) -> object:
        return {}

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


def test_authoring_feedback_identifies_failed_source_without_hiding_other_defects():
    import json

    run = AttributionRun.open(run_id="feedback-source", session_id="feedback-session")
    handle = run.ingest_tool_result(
        call_id="source",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Current cash",
                display_value="50,000 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("50000"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="cash",
            )
        ],
    )[0]
    draft = f"Cash is [50,000 month](value:{handle.alias}) and rent is 12000 HKD."
    feedback = _answer_authoring_feedback(draft, snapshot_provider=run.freeze)
    assert feedback
    defects = json.loads(feedback.split("\n", 1)[1])
    source = next(d for d in defects if d["code"] == "VALUE_LABEL_MISMATCH")[
        "selected_source"
    ]
    assert source["label"] == "Current cash"
    assert source["ref"] == "v1"
    assert source["unit"] == "HKD"
    assert any(
        d["code"] == "BARE_QUANTITY" and "12000" in d["message"] for d in defects
    )


def test_authoring_feedback_keeps_nonblank_answer_when_snapshot_unavailable():
    def unavailable():
        raise RuntimeError("snapshot unavailable")

    assert (
        _answer_authoring_feedback(
            "A complete existing answer.", snapshot_provider=unavailable
        )
        is None
    )


class _RecordingClient(_Client):
    def __init__(self, output_text: str) -> None:
        self.output_text = output_text
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return {"output_text": self.output_text}


def _final_identity() -> dict[str, object]:
    return {
        "response_id": None,
        "item_id": "test-final-answer",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


def _context(
    run_id: str,
    *,
    client: ProviderClientProtocol | None = None,
    query: str = "Check the answer",
    automation_id: str | None = None,
) -> TurnExecutionContext:
    request = TurnRequest(
        run_id=run_id,
        query=query,
        provider=ProviderName.XAI,
        session_id="session-verification",
        metadata={"automation_id": automation_id} if automation_id else {},
    )
    return TurnExecutionContext(
        request=request,
        provider=ResolvedProvider(
            name=ProviderName.XAI,
            model="grok-test",
            client=client or _Client(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
        emitter=RunEventEmitter(run_id=run_id),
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
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == (
        "Lydia appears in 4 recent transactions."
    )
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY",
        "UNCITED_VERIFIABLE_CLAIM",
    }
    assert result.answer.attribution.issues[0].severity == "warning"
    assert result.answer.attribution.assessments[0].status == "unsupported"
    assert context.emitter.events == ()


@pytest.mark.asyncio
async def test_answer_verifier_compiles_publication_independently_from_body() -> None:
    context = _context(
        "run-independent-publication",
        automation_id="00000000-0000-4000-8000-000000000001",
    )
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="The full report starts with operational context.",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
        automation_finalization=AutomationFinalizationDraft(
            title="Cash runway improved",
            summary="Lower spending extended the available runway by 3 months.",
            body_markdown="The full report starts with operational context.",
        ),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.answer.document.plain_text == (
        "The full report starts with operational context."
    )
    assert result.publication is not None
    assert result.publication.title == "Cash runway improved"
    assert result.publication.summary == (
        "Lower spending extended the available runway by 3 months."
    )
    assert result.publication.title_document.document_id == (
        "run-independent-publication:publication:title"
    )
    assert result.publication.summary_document.document_id == (
        "run-independent-publication:publication:summary"
    )
    assert (
        result.publication.title_document.document_id
        != result.answer.document.document_id
    )
    # The independent summary asserts an uncited financial improvement.
    assert result.publication.verification_status == "flagged"


@pytest.mark.asyncio
async def test_answer_verifier_rejects_automation_without_atomic_finalization() -> None:
    context = _context(
        "run-missing-finalization",
        automation_id="00000000-0000-4000-8000-000000000001",
    )
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="A text-only Automation response must not be published.",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    with pytest.raises(
        AttributionContractError,
        match="required atomic finalization",
    ):
        await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)


@pytest.mark.asyncio
async def test_answer_verifier_rejects_automation_body_mismatch() -> None:
    context = _context(
        "run-finalization-body-mismatch",
        automation_id="00000000-0000-4000-8000-000000000001",
    )
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="The streamed answer body.",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
        automation_finalization=AutomationFinalizationDraft(
            title="Final title",
            summary="Final summary",
            body_markdown="A different atomic body.",
        ),
    )

    with pytest.raises(
        AttributionContractError,
        match="must match its atomic finalization body",
    ):
        await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)


@pytest.mark.asyncio
async def test_answer_verifier_propagates_compiler_runtime_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = _context("run-verification-runtime-degraded")
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="The streamed financial answer remains visible.",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    def _raise_compile_error(**_kwargs):
        raise RuntimeError("compiler unavailable")

    monkeypatch.setattr(
        "vestry.runtime.loop.execution._compile_answer_for_delivery",
        _raise_compile_error,
    )

    with pytest.raises(RuntimeError, match="compiler unavailable"):
        await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)


@pytest.mark.asyncio
async def test_answer_verifier_resolves_short_model_value_references() -> None:
    context = _context("run-short-reference")
    run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    (handle,) = run.ingest_tool_result(
        call_id="call-balance",
        tool_name="quant_get_balance",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Net Worth",
                display_value="HKD 93,144.81",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("93144.81"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="balance-v1",
                locator="balance.net_worth",
            ),
        ),
    )
    agent = AgentOutcome(
        draft_markdown="当前净资产为 [HKD 93,144.81](value:v1)。",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "passed"
    assert result.answer.document.plain_text == "当前净资产为 HKD 93,144.81。"
    assert result.record.checked_mention_count == 1
    assert {
        inline.evidence_id
        for block in result.answer.document.blocks
        for inline in block.inlines
        if inline.type == "evidence_value"
    } == {handle.evidence_id}
    assert not result.answer.attribution.issues


@pytest.mark.asyncio
async def test_answer_verifier_removes_internal_formula_metadata_from_user_text() -> (
    None
):
    context = _context("run-internal-formula-metadata")
    run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    run.ingest_tool_result(
        call_id="call-formula",
        tool_name="quant_get_cashflow",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Gym monthly fee",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="charges.gym",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="App subscription one",
                display_value="HKD 32.64",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("32.64"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="charges.app_one",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="App subscription two",
                display_value="HKD 20.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="charges.app_two",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Fixed monthly charges",
                display_value="HKD 152.64",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("152.64"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="calc-v1",
                locator="charges.total",
                derivation=DecimalExpressionDerivationDraft(
                    expression="x0 + x1 + x2",
                    inputs=(
                        EvidenceDerivationInput(locator="charges.gym"),
                        EvidenceDerivationInput(locator="charges.app_one"),
                        EvidenceDerivationInput(locator="charges.app_two"),
                    ),
                ),
            ),
        ),
    )
    agent = AgentOutcome(
        draft_markdown=(
            "其中健身房月费与 App 订阅等固定月初扣款合计 [HKD 152.64](value:v4)"
            "（其中健身房月费 [HKD 100.00](value:v1)，"  # noqa: RUF001
            "通过 `quant_get_cashflow` 叠加 v1+v2+v3），叠加机场交通。"  # noqa: RUF001
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "passed"
    assert result.answer.document.plain_text == (
        "其中健身房月费与 App 订阅等固定月初扣款合计 HKD 152.64"
        "（其中健身房月费 HKD 100.00），"  # noqa: RUF001
        "叠加机场交通。"
    )
    assert all(
        token not in result.answer.document.plain_text
        for token in ("quant_get_cashflow", "v1", "v2", "v3")
    )
    assert result.answer.attribution.formulas
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "INTERNAL_EVIDENCE_REFERENCE_REMOVED",
        "INTERNAL_TOOL_NAME_REMOVED",
    }

    reference_result = await AnswerVerifier(guardian_agent=GuardianAgent())(
        context,
        AgentOutcome(
            draft_markdown="The inputs v1+v2 support the conclusion.",
            draft_visibility="user",
            final_response_identity=_final_identity(),
            attribution_snapshot=run.freeze(),
        ),
    )
    assert reference_result.answer.document.plain_text == (
        "The inputs support the conclusion."
    )
    assert reference_result.record.status == "passed"
    assert reference_result.record.checked_citation_group_count == 1
    assert len(reference_result.answer.attribution.edges) == 1
    assert len(reference_result.answer.attribution.edges[0].bindings) == 2


@pytest.mark.asyncio
async def test_answer_verifier_removes_failed_tool_name_without_evidence() -> None:
    context = _context("run-failed-tool-name")
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown=(
            "The result remains available (computed by `quant_get_cashflow`)."
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
        tool_calls=(
            ToolCallRecord(
                call_id="call-failed-formula",
                tool_name="quant_get_cashflow",
            ),
        ),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "passed"
    assert result.answer.document.plain_text == "The result remains available."
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "INTERNAL_TOOL_NAME_REMOVED"
    }


@pytest.mark.asyncio
async def test_answer_verifier_does_not_bind_value_slots_to_preceding_prose() -> None:
    context = _context("run-detached-value-reconciliation")
    run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    for position, (label, value) in enumerate(
        (
            ("Current period expense", "897.50"),
            ("Previous period expense", "5185.19"),
        ),
        start=1,
    ):
        run.ingest_tool_result(
            call_id=f"call-expense-{position}",
            tool_name="quant_get_expenses",
            drafts=(
                EvidenceDraft(
                    source="quant",
                    kind="fact",
                    label=label,
                    display_value=f"HKD {Decimal(value):,.2f}",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal(value),
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                    ),
                    source_revision="expenses-v1",
                    locator=f"expenses.{position}",
                ),
            ),
        )
    agent = AgentOutcome(
        draft_markdown=(
            "本周总支出 897.50 HKD，比上周同期的 5,185.19 HKD 低。\n\n"  # noqa: RUF001
            "[value:v1]\n\n"
            "[value:v2]"
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    evidence_values = [
        inline
        for block in result.answer.document.blocks
        if block.type == "paragraph"
        for inline in block.inlines
        if inline.type == "evidence_value"
    ]
    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == (
        "本周总支出 897.50 HKD，比上周同期的 5,185.19 HKD 低。\n\n"  # noqa: RUF001
        "HKD 897.50\n\nHKD 5,185.19"
    )
    assert len(result.answer.document.blocks) == 3
    assert len(evidence_values) == 2
    first_claim = result.answer.attribution.claims[0]
    assert not any(
        edge.claim_id == first_claim.claim_id
        for edge in result.answer.attribution.edges
    )
    assert result.record.checked_mention_count == 2
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY",
        "UNCITED_VERIFIABLE_CLAIM",
    }


@pytest.mark.asyncio
async def test_answer_verifier_does_not_repair_sign_from_another_value_slot() -> None:
    context = _context("run-detached-signed-value")
    run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    run.ingest_tool_result(
        call_id="call-expense-change",
        tool_name="quant_get_expenses",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Expense change rate",
                display_value="-82.69%",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("-82.69"),
                    dimension="percentage",
                    canonical_unit="%",
                ),
                source_revision="expenses-v1",
                locator="expenses.change_rate",
            ),
        ),
    )
    agent = AgentOutcome(
        draft_markdown="支出下降 82.69%。\n\n[value:v1]",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == "支出下降 82.69%。\n\n-82.69%"
    assert len(result.answer.document.blocks) == 2
    first_claim = result.answer.attribution.claims[0]
    assert not any(
        edge.claim_id == first_claim.claim_id
        for edge in result.answer.attribution.edges
    )
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY",
        "UNCITED_VERIFIABLE_CLAIM",
    }


@pytest.mark.asyncio
async def test_answer_verifier_binds_every_transaction_amount_by_short_reference() -> (
    None
):
    context = _context("run-transaction-short-references")
    run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    handles = run.ingest_tool_result(
        call_id="call-transactions",
        tool_name="ledger_transactions_query",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=f"Transaction {position} amount",
                display_value=f"HKD {Decimal(position * 10):,.2f}",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(position * 10),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope=f"2026-07-{position:02d}",
                    entity_scope=f"transaction:tx-{position}",
                    measure="transaction_amount",
                ),
                source_revision="transactions-v1",
                locator=f"items.{position - 1}.amount",
            )
            for position in range(1, 16)
        ),
    )
    rows = "\n".join(
        f"| 2026-07-{position:02d} | 交易项目 | "
        f"[HKD {Decimal(position * 10):,.2f}](value:v{position}) |"
        for position in range(1, 16)
    )
    agent = AgentOutcome(
        draft_markdown=(f"| 日期 | 描述 | 金额 |\n| --- | --- | --- |\n{rows}"),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    evidence_value_inlines = [
        inline
        for block in result.answer.document.blocks
        for row in block.rows
        for cell in row
        for inline in cell.inlines
        if inline.type == "evidence_value"
    ]
    assert result.record.status == "passed"
    assert result.record.checked_mention_count == 15
    assert [inline.evidence_id for inline in evidence_value_inlines] == [
        handle.evidence_id for handle in handles
    ]
    assert "BARE_QUANTITY" not in {
        issue.code for issue in result.answer.attribution.issues
    }


@pytest.mark.asyncio
async def test_answer_verifier_unwraps_evidence_table_from_code_fence() -> None:
    context = _context("run-fenced-evidence-table")
    run = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    )
    (handle,) = run.ingest_tool_result(
        call_id="call-fenced-table",
        tool_name="quant_get_expenses",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining expense",
                display_value="HKD 28,479.19",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("28479.19"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="expense-v1",
                locator="expense_breakdown.categories.dining.amount",
            ),
        ),
    )
    agent = AgentOutcome(
        draft_markdown=(
            "```text\n| 类别 | 金额 |\n| --- | --- |\n"
            "| 餐饮 | [HKD 28,479.19](value:v1) |\n```"
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    table = result.answer.document.blocks[0]
    assert table.type == "table"
    assert result.record.status == "passed"
    assert result.record.checked_mention_count == 1
    assert any(
        inline.type == "evidence_value" and inline.evidence_id == handle.evidence_id
        for row in table.rows
        for cell in row
        for inline in cell.inlines
    )
    assert "```" not in result.answer.document.plain_text
    assert not result.answer.attribution.issues


@pytest.mark.asyncio
async def test_answer_verifier_delivers_integrity_errors_as_low_confidence_flags() -> (
    None
):
    class _IntegrityIssueGuardian:
        def validate(self, answer):
            claim_id = answer.attribution.claims[0].claim_id
            return AttributionValidationReport(
                is_valid=False,
                issues=(
                    AttributionIssue(
                        code="SOURCE_VALUE_HASH_MISMATCH",
                        severity="error",
                        message="Canonical source value changed.",
                        claim_id=claim_id,
                    ),
                ),
                checked_claim_count=1,
                checked_mention_count=0,
                checked_formula_count=0,
                checked_citation_group_count=0,
            )

    context = _context("run-integrity-flag")
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="The current balance requires review.",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=_IntegrityIssueGuardian())(
        context,
        agent,
    )

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == agent.draft_markdown
    assert result.answer.attribution.assessments[0].status == "unverifiable"
    assert result.answer.attribution.assessments[0].confidence == 0
    assert "SOURCE_VALUE_HASH_MISMATCH" in {
        issue.code for issue in result.answer.attribution.issues
    }


@pytest.mark.asyncio
async def test_answer_verifier_rejects_attribution_contract_violation() -> None:
    context = _context("run-compile-degraded")
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown=(
            "The financial brief remains visible.\n\n"
            "[proposal:unknown-group] trailing explanation"
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    with pytest.raises(AttributionContractError):
        await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)


@pytest.mark.asyncio
async def test_answer_verifier_preserves_answer_when_guardian_is_unavailable() -> None:
    class _UnavailableGuardian:
        def validate(self, _answer):
            raise RuntimeError("guardian unavailable")

    context = _context("run-guardian-unavailable")
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="The balance is HKD 1,000.00.",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=_UnavailableGuardian())(
        context,
        agent,
    )

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == agent.draft_markdown
    assert result.answer.attribution.assessments[0].status == "unverifiable"
    assert result.answer.attribution.assessments[0].confidence == 0
    assert "VERIFICATION_UNAVAILABLE" in {
        issue.code for issue in result.answer.attribution.issues
    }


@pytest.mark.asyncio
async def test_answer_verifier_preserves_full_answer_for_strict_authoring_defects() -> (
    None
):
    client = _RecordingClient("must not replace the original answer")
    context = _context(
        "run-strict-attribution",
        client=client,
        query="严格走 evidence 链路，每一个数字都必须有来源，包括计算公式。",  # noqa: RUF001
    )
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-verification",
    ).freeze()
    draft = " / ".join(f"record {index}" for index in range(1, 11))
    agent = AgentOutcome(
        draft_markdown=draft,
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == draft
    assert all(
        f"record {index}" in result.answer.document.plain_text for index in range(1, 11)
    )
    assert client.calls == []
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY",
        "UNCITED_VERIFIABLE_CLAIM",
    }


@pytest.mark.asyncio
async def test_answer_verifier_does_not_infer_contextual_omitted_value() -> None:
    run_id = "run-strict-placeholder"
    attribution_run = AttributionRun.open(
        run_id=run_id,
        session_id="session-verification",
    )
    handle = attribution_run.ingest_tool_result(
        call_id="call-ledger",
        tool_name="ledger_transactions_query",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Kiona Birdie dinner amount",
                display_value="HKD 1,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("1000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="items.0.amount",
            ),
        ),
    )[0]
    client = _RecordingClient(
        f"Kiona Birdie 晚餐金额：[value:{handle.alias}]。"  # noqa: RUF001
    )
    context = _context(
        run_id,
        client=client,
        query="严格走 evidence citation 链路，金额不能使用占位符。",  # noqa: RUF001
    )
    agent = AgentOutcome(
        draft_markdown=(
            f"Confirmed amount: [value:{handle.alias}], other…context.\n\n"
            "Kiona Birdie 晚餐金额为…。"
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=attribution_run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert client.calls == []
    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == (
        "Confirmed amount: HKD 1,000.00, other…context.\n\nKiona Birdie 晚餐金额为…。"
    )
    claims = {claim.claim_id: claim for claim in result.answer.attribution.claims}
    omissions = [
        issue
        for issue in result.answer.attribution.issues
        if issue.code == "OMITTED_EXACT_VALUE_PLACEHOLDER"
    ]
    assert len(omissions) == 1
    assert claims[omissions[0].claim_id].claim_text == "Kiona Birdie 晚餐金额为…。"
    assert result.record.checked_mention_count == 1


@pytest.mark.asyncio
async def test_answer_verifier_flags_unmarked_scoped_budget_values() -> None:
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
            "2026-07 预算 HKD 20,000.00, 已花 HKD 21,634.26, 整体使用率 108.17%。"
        ),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=attribution_run.freeze(),
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == agent.draft_markdown
    assert result.record.checked_mention_count == 0
    assert len(result.answer.attribution.evidence) == 0
    assert sorted(issue.code for issue in result.answer.attribution.issues) == [
        "BARE_QUANTITY",
        "BARE_QUANTITY",
        "BARE_QUANTITY",
        "UNCITED_VERIFIABLE_CLAIM",
    ]
