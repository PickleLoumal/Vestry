from __future__ import annotations

from decimal import Decimal

from vestry.agents.guardian import GuardianAgent
from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observation_to_evidence,
)


def _quarter_spend_draft(
    *,
    label: str,
    value: str,
    period: str,
    locator: str,
) -> EvidenceDraft:
    return observation_to_evidence(
        EvidenceObservation(
            source="quant",
            kind="metric",
            label=label,
            display_value=f"{Decimal(value):,.2f} HKD",
            numeric_value=Decimal(value),
            unit="currency",
            currency="HKD",
            locator=locator,
            metric_id="category_spend",
            entity_id="旅行",
            period_id=period,
            entity_scope="旅行",
            temporal_scope=period,
            aggregation="sum",
            source_authority="current_run_live",
            allowed_display_quantums=(Decimal("1"),),
        ),
        source_revision="quant-semantic-v1",
    )


def _currency_draft(
    *,
    label: str,
    value: str,
    display_value: str,
    metric_id: str,
    period: str,
    locator: str,
    entity_scope: str,
    entity_id: str,
    metadata: dict[str, object] | None = None,
) -> EvidenceDraft:
    return observation_to_evidence(
        EvidenceObservation(
            source="quant" if metric_id != "transaction_amount" else "ledger",
            kind="metric",
            label=label,
            display_value=display_value,
            numeric_value=Decimal(value),
            unit="currency",
            currency="HKD",
            locator=locator,
            metric_id=metric_id,
            entity_id=entity_id,
            period_id=period,
            entity_scope=entity_scope,
            temporal_scope=period,
            metadata={
                "scope_payload": {"as_of": "2026-07-29"},
                **(metadata or {}),
            },
            source_authority="current_run_live",
            allowed_display_quantums=(Decimal("0.01"),),
        ),
        source_revision="semantic-scope-v1",
    )


def test_plain_report_title_scopes_unique_daily_balance_values() -> None:
    run = AttributionRun.open(
        run_id="run-report-title-scope",
        session_id="session-semantic",
    )
    net_worth, liquid_assets, _monthly_decoy = run.ingest_tool_result(
        call_id="call-balance",
        tool_name="quant_get_balance",
        drafts=(
            _currency_draft(
                label="Net Worth",
                value="89062.00801391112",
                display_value="HKD 89,062.01",
                metric_id="net_worth",
                period="2026-07-29",
                locator="balance.net_worth",
                entity_scope="ledger:ledger-1",
                entity_id="ledger:ledger-1",
            ),
            _currency_draft(
                label="Liquid Assets",
                value="98674.8921",
                display_value="HKD 98,674.89",
                metric_id="liquid_assets",
                period="2026-07-29",
                locator="balance.liquid_assets",
                entity_scope="ledger:ledger-1",
                entity_id="ledger:ledger-1",
            ),
            _currency_draft(
                label="Monthly budget",
                value="25000.00",
                display_value="HKD 25,000.00",
                metric_id="budget_amount",
                period="2026-07",
                locator="budget.total",
                entity_scope="budget_plan",
                entity_id="budget_plan",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "7月29日 CFO 晚间简报\n\n"
            "Net Worth HKD 89,062.01，Liquid Assets HKD 98,674.89。"  # noqa: RUF001
        ),
        evidence=run.freeze(),
    )

    bound_ids = {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert bound_ids == {net_worth.evidence_id, liquid_assets.evidence_id}
    assert not [
        issue
        for issue in compiled.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]

def test_daily_transaction_scope_does_not_conflict_with_month_prefix() -> None:
    run = AttributionRun.open(
        run_id="run-daily-month-prefix",
        session_id="session-semantic",
    )
    transaction, _monthly_decoy = run.ingest_tool_result(
        call_id="call-transactions",
        tool_name="ledger_transactions_query",
        drafts=(
            _currency_draft(
                label="午餐小馄饨炸酱面 expense (2026-07-29)",
                value="74.7000",
                display_value="HKD 74.70",
                metric_id="transaction_amount",
                period="2026-07-29",
                locator="items.0.amount",
                entity_scope="transaction:txn-1",
                entity_id="category:dining",
                metadata={
                    "account_name": "HSBC Mastercard",
                    "category": "餐饮",
                    "transaction_description": "午餐小馄饨炸酱面",
                },
            ),
            _currency_draft(
                label="Monthly budget",
                value="25000.00",
                display_value="HKD 25,000.00",
                metric_id="budget_amount",
                period="2026-07",
                locator="budget.total",
                entity_scope="budget_plan",
                entity_id="budget_plan",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "今日消费均为餐饮：午餐小馄饨炸酱面 "  # noqa: RUF001
            "HKD 74.70（HSBC Mastercard）。"  # noqa: RUF001
        ),
        evidence=run.freeze(),
    )

    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {transaction.evidence_id}
    assert not [
        issue
        for issue in compiled.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]


def test_first_binding_accepts_only_a_declared_exact_presentation() -> None:
    run = AttributionRun.open(
        run_id="run-semantic-presentation",
        session_id="session-semantic",
    )
    (handle,) = run.ingest_tool_result(
        call_id="call-q1",
        tool_name="quant_deep_scan",
        drafts=(
            _quarter_spend_draft(
                label="旅行 Q1 支出",
                value="18047.40",
                period="Q1",
                locator="categories.travel.q1",
            ),
        ),
    )

    item = run.freeze().evidence[0]
    assert item.quantity is not None
    assert item.quantity.decimal_value == Decimal("18047.40")
    assert {
        presentation.display_decimal for presentation in item.presentations
    } == {Decimal("18047.40"), Decimal("18047")}

    compiled = AnswerAttributor.compile(
        raw_markdown="旅行 Q1 支出为 18,047 HKD。",
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == "旅行 Q1 支出为 18,047.40 HKD。"
    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {handle.evidence_id}
    assert not [
        issue
        for issue in compiled.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]


def test_comparison_table_materializes_delta_and_growth_from_row_premises() -> None:
    run = AttributionRun.open(
        run_id="run-semantic-table",
        session_id="session-semantic",
    )
    run.ingest_tool_result(
        call_id="call-comparison",
        tool_name="quant_deep_scan",
        drafts=(
            _quarter_spend_draft(
                label="旅行 Q1 支出",
                value="18047.40",
                period="Q1",
                locator="categories.travel.q1",
            ),
            _quarter_spend_draft(
                label="旅行 Q2 支出",
                value="34309.35",
                period="Q2",
                locator="categories.travel.q2",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "| 类别 | Q1 支出 | Q2 支出 | 变动金额 | 增幅 |\n"
            "|---|---:|---:|---:|---:|\n"
            "| 旅行 | 18,047 HKD | 34,309 HKD | +16,262 HKD | +90% |"
        ),
        evidence=run.freeze(),
    )
    formulas = compiled.attribution.formulas
    derived = [
        item
        for item in compiled.attribution.evidence
        if item.source_authority == "current_run_derivation"
    ]

    assert {formula.expression for formula in formulas} == {
        "x1 - x0",
        "(x1 - x0) / x0 * 100",
    }
    assert {item.display_value for item in derived} == {
        "16,262 HKD",
        "90%",
    }
    assert {
        item.quantity.decimal_value
        for item in derived
        if item.quantity is not None
    } == {
        Decimal("16261.95"),
        (Decimal("34309.35") - Decimal("18047.40"))
        / Decimal("18047.40")
        * Decimal(100),
    }
    assert all(item.presentations for item in derived)
    assert not [
        issue
        for issue in compiled.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]
    assert GuardianAgent().validate(compiled).is_valid is True


def test_historical_profile_requires_an_explicit_handle_for_numeric_authority() -> None:
    run = AttributionRun.open(
        run_id="run-historical-authority",
        session_id="session-semantic",
    )
    (handle,) = run.ingest_tool_result(
        call_id="call-memory",
        tool_name="dream_profile_read",
        drafts=(
            EvidenceDraft(
                source="user",
                kind="fact",
                label="Historical savings target",
                display_value="HKD 100,000",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100000"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="savings_target",
                ),
                source_revision="dream-v1",
                locator="profile.savings_target",
            ),
        ),
    )

    automatic = AnswerAttributor.compile(
        raw_markdown="储蓄目标为 HKD 100,000。",
        evidence=run.freeze(),
    )
    explicit = AnswerAttributor.compile(
        raw_markdown=f"历史记录中的储蓄目标为 [value:{handle.alias}]。",
        evidence=run.freeze(),
    )

    assert automatic.document.plain_text == "储蓄目标为 HKD 100,000。"
    assert any(
        issue.code == "BARE_QUANTITY"
        for issue in automatic.attribution.issues
    )
    assert explicit.document.plain_text == "历史记录中的储蓄目标为 HKD 100,000。"
    assert not [
        issue
        for issue in explicit.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]
