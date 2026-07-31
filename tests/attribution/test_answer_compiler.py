from __future__ import annotations

from decimal import Decimal

from vestry.agents.guardian import GuardianAgent
from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)


def test_value_alias_compiles_to_typed_ast_and_preserves_each_mention() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-06",
                ),
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"**Balance: [value:{handle.alias}].** Again [value:{handle.alias}]."
        ),
        evidence=run.freeze(),
    )

    paragraph = compiled.document.blocks[0]
    evidence_nodes = [
        inline for inline in paragraph.inlines if inline.type == "evidence_value"
    ]
    citation_nodes = [
        inline for inline in paragraph.inlines if inline.type == "terminal_citation"
    ]
    assert len(evidence_nodes) == 2
    assert len(citation_nodes) == 2
    assert len(compiled.attribution.citation_groups) == 2
    assert evidence_nodes[0].mention_id != evidence_nodes[1].mention_id
    assert evidence_nodes[0].evidence_id == handle.evidence_id
    assert evidence_nodes[0].marks == ("strong",)
    assert "[value:" not in compiled.document.plain_text
    assert compiled.document.plain_text.count("HKD 10,000.00") == 2
    assert len(compiled.attribution.claims) == 2
    assert len(compiled.attribution.edges) == 2


def test_repeated_exact_quantity_reuses_the_established_value_binding() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Verified value: [value:{handle.alias}]. An uncited copy is HKD 10,000.00."
        ),
        evidence=run.freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    paragraph = compiled.document.blocks[0]
    mentions = [
        inline for inline in paragraph.inlines if inline.type == "evidence_value"
    ]
    assert len(mentions) == 2
    assert {mention.evidence_id for mention in mentions} == {handle.evidence_id}
    assert len(compiled.attribution.citation_groups) == 2
    assert all(
        assessment.status == "verified_direct"
        for assessment in compiled.attribution.assessments
    )


def test_repeated_count_reuses_the_established_value_binding() -> None:
    run = AttributionRun.open(run_id="run-count-repeat", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-count",
        tool_name="ledger_transactions_query",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Matched transaction count",
                display_value="10",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10"),
                    dimension="count",
                    canonical_unit="count",
                    measure="transaction_count",
                    entity_scope="ledger_transactions",
                ),
                source_revision="ledger-v1",
                locator="matched_count",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Matched transaction count: [value:{handle.alias}] transactions. "
            "The audited transaction count is still 10 transactions."
        ),
        evidence=run.freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    assert compiled.document.plain_text.count("10") == 2

    first_binding = AnswerAttributor.compile(
        raw_markdown="Matched transaction count: 10.",
        evidence=run.freeze(),
    )
    assert not [
        issue
        for issue in first_binding.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]
    assert {
        binding.evidence_id
        for edge in first_binding.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {handle.evidence_id}


def test_unitless_count_display_binds_from_canonical_producer_labels() -> None:
    run = AttributionRun.open(
        run_id="run-producer-count-labels",
        session_id="session-a",
    )
    subscription, card = run.ingest_tool_result(
        call_id="call-producer-count-labels",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Subscription count",
                display_value="3",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("3"),
                    dimension="count",
                    canonical_unit="count",
                    measure="subscription_count",
                    entity_scope="subscriptions",
                ),
                source_revision="ledger-v1",
                locator="subscriptions.count",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Credit-card statement preview count",
                display_value="2",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("2"),
                    dimension="count",
                    canonical_unit="count",
                    measure="card_count",
                    entity_scope="credit_cards",
                ),
                source_revision="ledger-v1",
                locator="credit_cards.count",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "Subscription count: 3. Credit-card statement preview count: 2."
        ),
        evidence=run.freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {subscription.evidence_id, card.evidence_id}


def test_unitless_number_does_not_reuse_established_currency_binding() -> (
    None
):
    run = AttributionRun.open(
        run_id="run-currency-count-collision",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-average",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="HKD 4,779.92",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="monthly_average",
                    entity_scope="Dining",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            ),
        ),
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Dining average: [value:{handle.alias}]. "
            "Average attendance was 4,780 guests."
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "Dining average: HKD 4,779.92. Average attendance was 4,780 guests."
    )
    assert compiled.document.plain_text.count("HKD 4,779.92") == 1
    assert any(
        issue.code == "BARE_QUANTITY" for issue in compiled.attribution.issues
    )


def test_unknown_scope_does_not_reuse_established_explicit_currency_binding() -> (
    None
):
    run = AttributionRun.open(
        run_id="run-explicit-currency-scope-collision",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-average",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="HKD 4,779.92",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="monthly_average",
                    entity_scope="Dining",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            ),
        ),
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Dining monthly average: [value:{handle.alias}]. "
            "Acme invoice: HKD 4,779.92."
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "Dining monthly average: HKD 4,779.92. "
        "Acme invoice: HKD 4,779.92."
    )
    assert any(
        issue.code == "BARE_QUANTITY" for issue in compiled.attribution.issues
    )
    assert sum(
        len(binding.value_mention_ids)
        for edge in compiled.attribution.edges
        for binding in edge.bindings
    ) == 1


def test_single_candidate_binding_requires_every_structured_scope_facet() -> None:
    run = AttributionRun.open(
        run_id="run-single-candidate-hard-facets",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-single-candidate",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="HKD 4,779.92",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="monthly_average",
                    entity_scope="Dining",
                    temporal_scope="2026-07",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            ),
        ),
    )[0]
    snapshot = run.freeze()
    conflicting_lines = (
        "Acme monthly average for 2026-07 actual: HKD 4,779.92.",
        "Dining monthly average for 2026-08 actual: HKD 4,779.92.",
        "Dining monthly average for 2026-07 forecast: HKD 4,779.92.",
    )

    for index, raw_markdown in enumerate(conflicting_lines):
        compiled = AnswerAttributor.compile(
            raw_markdown=raw_markdown,
            evidence=snapshot,
            revision=index + 1,
        )

        assert all(
            binding.evidence_id != handle.evidence_id
            or not binding.value_mention_ids
            for edge in compiled.attribution.edges
            for binding in edge.bindings
        )
        assert any(
            issue.code == "BARE_QUANTITY" for issue in compiled.attribution.issues
        )


def test_bare_quantity_binding_reuses_context_but_rejects_conflicting_scope() -> None:
    run = AttributionRun.open(run_id="run-scoped-binding", session_id="session-a")
    social, dining = run.ingest_tool_result(
        call_id="call-budget",
        tool_name="budget_execution_analysis",
        drafts=tuple(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=f"{scope} spending",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope=scope,
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator=f"categories.{scope}",
            )
            for scope in ("社交", "餐饮")
        ),
    )
    run.ingest_tool_result(
        call_id="call-budget-unique",
        tool_name="budget_execution_analysis",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="社交 remaining budget",
                display_value="HKD 200.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("200.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="社交",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="categories.社交.remaining",
            ),
        ),
    )
    raw_markdown = "2026-07 社交: HKD 100.00\n未标注: HKD 100.00\n餐饮: HKD 200.00"

    compiled = AnswerAttributor.compile(
        raw_markdown=raw_markdown,
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == raw_markdown
    assert {item.evidence_id for item in compiled.attribution.evidence} == {
        social.evidence_id
    }
    assert dining.evidence_id not in {
        item.evidence_id for item in compiled.attribution.evidence
    }
    assert [issue.code for issue in compiled.attribution.issues] == [
        "BARE_QUANTITY",
        "BARE_QUANTITY",
    ]


def test_bare_quantity_binding_rejects_cross_facet_candidate_ranking() -> None:
    run = AttributionRun.open(
        run_id="run-cross-facet-candidates",
        session_id="session-a",
    )
    social_july, dining_august = run.ingest_tool_result(
        call_id="call-category-spending",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="July social spending",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="spending",
                    entity_scope="社交",
                    temporal_scope="2026-07",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="spending.social_july",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="August dining forecast",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="spending",
                    entity_scope="餐饮",
                    temporal_scope="2026-08",
                    scenario_id="forecast",
                ),
                source_revision="quant-v1",
                locator="spending.dining_august",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown="餐饮 2026-07 actual spending: HKD 100.00",
        evidence=run.freeze(),
    )

    value_binding_ids = {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert value_binding_ids.isdisjoint(
        {social_july.evidence_id, dining_august.evidence_id}
    )
    assert compiled.document.plain_text.endswith("HKD 100.00")
    assert any(
        issue.code == "BARE_QUANTITY" for issue in compiled.attribution.issues
    )


def test_bare_quantity_binding_rejects_explicit_time_and_scenario_conflicts() -> (
    None
):
    run = AttributionRun.open(
        run_id="run-context-scope-conflict",
        session_id="session-a",
    )
    july_actual, _august_forecast = run.ingest_tool_result(
        call_id="call-scoped-cash",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="July actual cash",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="cash",
                    temporal_scope="2026-07",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="cash.july_actual",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="August forecast cash",
                display_value="HKD 200.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("200.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="cash",
                    temporal_scope="2026-08",
                    scenario_id="forecast",
                ),
                source_revision="quant-v1",
                locator="cash.august_forecast",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown="2026-08 forecast cash is HKD 100.00.",
        evidence=run.freeze(),
    )

    assert all(
        binding.evidence_id != july_actual.evidence_id
        or not binding.value_mention_ids
        for edge in compiled.attribution.edges
        for binding in edge.bindings
    )
    assert compiled.document.plain_text == "2026-08 forecast cash is HKD 100.00."
    assert any(
        issue.code == "BARE_QUANTITY" for issue in compiled.attribution.issues
    )


def test_value_alias_repair_rejects_explicit_entity_scope_conflict() -> None:
    run = AttributionRun.open(
        run_id="run-alias-scope-conflict",
        session_id="session-a",
    )
    social, dining = run.ingest_tool_result(
        call_id="call-alias-scope",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Social spending",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="社交",
                    temporal_scope="2026-07",
                ),
                source_revision="quant-v1",
                locator="spending.social",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining spending",
                display_value="HKD 200.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("200.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="餐饮",
                    temporal_scope="2026-07",
                ),
                source_revision="quant-v1",
                locator="spending.dining",
            ),
        ),
    )
    snapshot = run.freeze().model_copy(
        update={
            "handles": (
                social.model_copy(update={"alias": f"e_1{'0' * 19}"}),
                dining.model_copy(update={"alias": f"e_2{'0' * 19}"}),
            )
        }
    )
    mistyped_dining_alias = f"e_2{'0' * 18}1"

    raw_markdown = (
        f"社交 2026-07 spending: [value:{mistyped_dining_alias}]."
    )
    repaired = AnswerAttributor.repair_value_references(
        raw_markdown=raw_markdown,
        evidence=snapshot,
    )

    assert repaired == raw_markdown

    dining_alias = snapshot.handles[1].alias
    compiled = AnswerAttributor.compile(
        raw_markdown=f"社交 2026-07 spending: [value:{dining_alias}].",
        evidence=snapshot,
    )
    assert compiled.document.plain_text == "社交 2026-07 spending: HKD 200.00."
    assert all(
        binding.evidence_id != dining.evidence_id
        or not binding.value_mention_ids
        for edge in compiled.attribution.edges
        for binding in edge.bindings
    )
    assert any(
        issue.code == "BARE_QUANTITY" for issue in compiled.attribution.issues
    )


def test_bare_quantity_binding_uses_explicit_measure_to_disambiguate() -> None:
    run = AttributionRun.open(
        run_id="run-measure-disambiguation",
        session_id="session-a",
    )
    gross, _net = run.ingest_tool_result(
        call_id="call-inflow",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Gross inflow",
                display_value="GBP 2,046.58",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("2046.58"),
                    dimension="currency",
                    canonical_unit="GBP",
                    currency="GBP",
                    measure="gross_inflow",
                    entity_scope="Fable Harbor",
                    temporal_scope="2032-07",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="inflow.gross",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Net inflow",
                display_value="GBP 2,046.58",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("2046.58"),
                    dimension="currency",
                    canonical_unit="GBP",
                    currency="GBP",
                    measure="net_inflow",
                    entity_scope="Fable Harbor",
                    temporal_scope="2032-07",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="inflow.net",
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "Fable Harbor gross inflow for 2032-07 actual was GBP 2,046.58."
        ),
        evidence=run.freeze(),
    )

    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {gross.evidence_id}
    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


def test_natural_dates_disambiguate_repeated_transaction_amounts() -> None:
    run = AttributionRun.open(
        run_id="run-natural-transaction-dates",
        session_id="session-a",
    )
    july_23, july_27 = run.ingest_tool_result(
        call_id="call-transactions",
        tool_name="ledger_transactions_query",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Boreal subscription expense (2026-07-23)",
                display_value="HKD 428.75",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("428.75"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="transaction_amount",
                    entity_scope="transaction:subscription",
                    temporal_scope="2026-07-23",
                ),
                source_revision="ledger-v1",
                locator="transactions.subscription.amount",
                metadata={
                    "account_name": "Boreal operating cash",
                    "transaction_description": "Boreal subscription",
                },
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Boreal storage expense (2026-07-27)",
                display_value="HKD 428.75",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("428.75"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="transaction_amount",
                    entity_scope="transaction:storage",
                    temporal_scope="2026-07-27",
                ),
                source_revision="ledger-v1",
                locator="transactions.storage.amount",
                metadata={
                    "account_name": "Boreal operating cash",
                    "transaction_description": "Boreal storage",
                },
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "- The Boreal operating cash expense transaction on July 23, 2026 "
            "amounts to HKD 428.75.\n"
            "- The Boreal operating cash expense transaction on July 27, 2026 "
            "amounts to HKD 428.75."
        ),
        evidence=run.freeze(),
    )

    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {july_23.evidence_id, july_27.evidence_id}
    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


def test_chinese_report_inherits_heading_and_run_temporal_scope() -> None:
    run = AttributionRun.open(
        run_id="run-chinese-report-scope",
        session_id="session-a",
    )
    live_scope = {"scope_payload": {"as_of": "2026-07-29"}}
    net_worth, liquid_assets = run.ingest_tool_result(
        call_id="call-balance",
        tool_name="quant_get_balance",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Net Worth",
                display_value="HKD 89,155.21",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("89155.21"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="net_worth",
                    temporal_scope="2026-07-29",
                ),
                source_revision="balance-v1",
                locator="balance.net_worth",
                metadata=live_scope,
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Liquid Assets",
                display_value="HKD 98,768.09",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("98768.09"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="liquid_assets",
                    temporal_scope="2026-07-29",
                ),
                source_revision="balance-v1",
                locator="balance.liquid_assets",
                metadata=live_scope,
            ),
        ),
    )
    today_spend = run.ingest_tool_result(
        call_id="call-expenses",
        tool_name="quant_get_expenses",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Daily spending",
                display_value="HKD 125.30",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("125.30"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="expense_total",
                    temporal_scope="2026-07-29",
                ),
                source_revision="expenses-v1",
                locator="expense_breakdown.total",
                metadata=live_scope,
            ),
        ),
    )[0]
    utilization, remaining = run.ingest_tool_result(
        call_id="call-budget",
        tool_name="budget_analyze_execution",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Budget utilization",
                display_value="95.03%",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("95.03"),
                    dimension="percentage",
                    canonical_unit="percent",
                    measure="budget_utilization",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="summary.utilization",
                metadata=live_scope,
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Budget remaining",
                display_value="HKD 1,242.98",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("1242.98"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="budget_remaining",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="summary.remaining",
                metadata=live_scope,
            ),
        ),
    )
    same_amount_today, hevy = run.ingest_tool_result(
        call_id="call-upcoming",
        tool_name="ledger_upcoming_payments_read",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Today dining",
                display_value="HKD 94.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("94.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="transaction_amount",
                    temporal_scope="2026-07-29",
                ),
                source_revision="payments-v1",
                locator="payments.today.amount",
                metadata={
                    **live_scope,
                    "transaction_description": "Dining",
                },
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Hevy upcoming payment",
                display_value="HKD 94.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("94.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="payment_amount",
                    temporal_scope="2026-08-01",
                ),
                source_revision="payments-v1",
                locator="payments.hevy.amount",
                metadata={
                    **live_scope,
                    "account_name": "Visa Gold",
                    "transaction_description": "Hevy",
                },
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "# 7月29日 CFO 每日财务监控简报\n\n"
            "**资产负债快照**：净资产 HKD 89,155.21，"  # noqa: RUF001
            "流动资产 HKD 98,768.09。\n\n"
            "**消费**：今日消费 HKD 125.30。\n\n"  # noqa: RUF001
            "**预算执行**：本月预算使用率 95.03%，"  # noqa: RUF001
            "七月预算剩余 HKD 1,242.98。\n\n"
            "## 8 月 1 日到期付款\n\n"
            "**到期付款**：Visa Gold 的 Hevy 扣款为 HKD 94.00。"  # noqa: RUF001
        ),
        evidence=run.freeze(),
    )

    bound_ids = {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert bound_ids == {
        net_worth.evidence_id,
        liquid_assets.evidence_id,
        today_spend.evidence_id,
        utilization.evidence_id,
        remaining.evidence_id,
        hevy.evidence_id,
    }
    assert same_amount_today.evidence_id not in bound_ids
    bare_messages = tuple(
        issue.message
        for issue in compiled.attribution.issues
        if issue.code == "BARE_QUANTITY"
    )
    assert all(
        surface not in message
        for surface in (
            "HKD 89,155.21",
            "HKD 98,768.09",
            "HKD 125.30",
            "95.03%",
            "HKD 1,242.98",
            "HKD 94.00",
        )
        for message in bare_messages
    )


def test_compatible_live_source_beats_less_scoped_dream_profile_value() -> None:
    run = AttributionRun.open(
        run_id="run-live-over-dream",
        session_id="session-a",
    )
    dream = run.ingest_tool_result(
        call_id="memory:dream-profile",
        tool_name="dream_profile_context",
        drafts=(
            EvidenceDraft(
                source="user",
                kind="fact",
                label="Dream profile amount",
                display_value="502.27 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("502.27"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="dream-v1",
                locator="dream.bytes/10:20",
            ),
        ),
    )[0]
    ledger = run.ingest_tool_result(
        call_id="call-upcoming",
        tool_name="ledger_upcoming_payments_read",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Pulse June installment",
                display_value="HKD 502.27",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("502.27"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="payment_amount",
                    temporal_scope="2026-08-18",
                ),
                source_revision="payments-v1",
                locator="payments.pulse.amount",
                metadata={
                    "scope_payload": {"as_of": "2026-07-29"},
                    "account_name": "Pulse HKD",
                    "transaction_description": "6月分期",
                },
            ),
        ),
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown="8 月 18 日 6月分期 502.27 HKD（Pulse HKD）到期。",  # noqa: RUF001
        evidence=run.freeze(),
    )

    bound_ids = {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert bound_ids == {ledger.evidence_id}
    assert dream.evidence_id not in bound_ids
    assert all(
        "502.27 HKD" not in issue.message
        for issue in compiled.attribution.issues
        if issue.code == "BARE_QUANTITY"
    )


def test_natural_date_range_and_label_semantics_bind_paginated_count() -> None:
    run = AttributionRun.open(
        run_id="run-paginated-count",
        session_id="session-a",
    )
    handles = []
    for page in (1, 2):
        handles.extend(
            run.ingest_tool_result(
                call_id=f"call-page-{page}",
                tool_name="ledger_transactions_query",
                drafts=(
                    EvidenceDraft(
                        source="ledger",
                        kind="fact",
                        label="Matched transaction count (Boreal)",
                        display_value="3",
                        quantity=CanonicalQuantity(
                            decimal_value=Decimal("3"),
                            dimension="count",
                            canonical_unit="count",
                            measure="transaction_count",
                            entity_scope="ledger:actor-a",
                            temporal_scope="2026-07-23/2026-07-28",
                        ),
                        source_revision=f"ledger-page-{page}",
                        locator=f"page.{page}.matched_count",
                    ),
                    EvidenceDraft(
                        source="ledger",
                        kind="fact",
                        label="Distinct transaction dates (Boreal)",
                        display_value="3",
                        quantity=CanonicalQuantity(
                            decimal_value=Decimal("3"),
                            dimension="count",
                            canonical_unit="count",
                            measure="transaction_activity_date_count",
                            entity_scope="ledger:actor-a",
                            temporal_scope="2026-07-23/2026-07-28",
                        ),
                        source_revision=f"ledger-page-{page}",
                        locator=f"page.{page}.distinct_date_count",
                    ),
                ),
            )
        )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "The Boreal operating cash account has 3 matched expense transactions "
            'with "Boreal" in HKD from July 23 to July 28, 2026.'
        ),
        evidence=run.freeze(),
    )

    bound_ids = {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert bound_ids == {handles[0].evidence_id}
    assert bound_ids.isdisjoint(
        {handles[1].evidence_id, handles[3].evidence_id}
    )
    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


def test_formula_output_binding_ignores_input_labels_in_same_clause() -> None:
    run = AttributionRun.open(
        run_id="run-formula-natural-output",
        session_id="session-a",
    )
    handles = run.ingest_tool_result(
        call_id="call-formula",
        tool_name="quant_eval_formula",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Boreal expense one",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="expense_one",
                ),
                source_revision="ledger-v1",
                locator="expenses.one",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Boreal expense two",
                display_value="HKD 50.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("50.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="expense_two",
                ),
                source_revision="ledger-v1",
                locator="expenses.two",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Boreal expense total",
                display_value="HKD 150.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("150.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="calc-v1",
                locator="expenses.total",
                derivation=EvidenceDerivationDraft(
                    expression="x0 + x1",
                    inputs=(
                        EvidenceDerivationInput(locator="expenses.one"),
                        EvidenceDerivationInput(locator="expenses.two"),
                    ),
                ),
            ),
        ),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "Boreal expense one and Boreal expense two sum to HKD 150.00."
        ),
        evidence=run.freeze(),
    )

    value_bindings = {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert value_bindings == {handles[2].evidence_id}
    assert compiled.attribution.assessments[0].status == "verified_derived"
    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


def test_bare_quantity_binding_accepts_catalog_scope_suffix_but_stays_local() -> None:
    run = AttributionRun.open(
        run_id="run-catalog-scope-suffix",
        session_id="session-a",
    )
    social, dining = run.ingest_tool_result(
        call_id="call-category-spending",
        tool_name="quant",
        drafts=tuple(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=f"{entity} monthly spending",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="spent",
                    entity_scope=entity,
                    temporal_scope="2026-07",
                    aggregation="monthly",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="monthly spent",
            )
            for entity in ("Social", "Dining")
        ),
    )
    snapshot = run.freeze()
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "* Social monthly spending = HKD 100.00; field=monthly spent; "
            "time=2026-07; entity=Social; measure=spent; aggregation=monthly; "
            "scenario=actual\n"
            "* Dining monthly spending = HKD 100.00; field=monthly spent; "
            "time=2026-07; entity=Dining; measure=spent; aggregation=monthly; "
            "scenario=actual"
        ),
        evidence=snapshot,
    )

    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {social.evidence_id, dining.evidence_id}
    assert len(compiled.attribution.claims) == 2
    assert all(
        "scenario=actual" in claim.claim_text
        for claim in compiled.attribution.claims
    )
    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]

    conflicting = AnswerAttributor.compile(
        raw_markdown=(
            "Social monthly spending = HKD 100.00; field=monthly spent; "
            "time=2026-07; entity=Dining; measure=spent; aggregation=monthly; "
            "scenario=actual"
        ),
        evidence=snapshot,
        revision=2,
    )
    cross_sentence = AnswerAttributor.compile(
        raw_markdown=(
            "Social monthly spending = HKD 100.00. "
            "field=monthly spent; time=2026-07; entity=Social; measure=spent; "
            "aggregation=monthly; scenario=actual"
        ),
        evidence=snapshot,
        revision=3,
    )
    miskeyed_scope = AnswerAttributor.compile(
        raw_markdown=(
            "Social monthly spending = HKD 100.00; field=Social; "
            "time=2026-07; entity=Unknown; measure=spent; "
            "aggregation=monthly; scenario=actual"
        ),
        evidence=snapshot,
        revision=4,
    )
    repeated_candidate = AnswerAttributor.compile(
        raw_markdown=(
            "Social monthly spending HKD 100.00 versus benchmark HKD 100.00; "
            "field=monthly spent; time=2026-07; entity=Social; measure=spent; "
            "aggregation=monthly; scenario=actual"
        ),
        evidence=snapshot,
        revision=5,
    )

    for answer in (
        conflicting,
        cross_sentence,
        miskeyed_scope,
        repeated_candidate,
    ):
        assert not {
            binding.evidence_id
            for edge in answer.attribution.edges
            for binding in edge.bindings
            if binding.value_mention_ids
        }
        assert any(
            issue.code == "BARE_QUANTITY"
            for issue in answer.attribution.issues
        )

    assert sum(
        issue.code == "BARE_QUANTITY"
        for issue in repeated_candidate.attribution.issues
    ) == 2

    noncandidate_number = AnswerAttributor.compile(
        raw_markdown=(
            "Social monthly spending = HKD 100.00 and score 42; "
            "field=monthly spent; time=2026-07; entity=Social; measure=spent; "
            "aggregation=monthly; scenario=actual"
        ),
        evidence=snapshot,
        revision=6,
    )
    assert {
        binding.evidence_id
        for edge in noncandidate_number.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {social.evidence_id}


def test_calendar_year_in_natural_month_phrase_is_not_a_bare_quantity() -> None:
    run = AttributionRun.open(
        run_id="run-natural-calendar",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-calendar-value",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="March operating cash",
                display_value="GBP 2,735.91",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("2735.91"),
                    dimension="currency",
                    canonical_unit="GBP",
                    currency="GBP",
                    measure="operating_cash",
                    entity_scope="Saffron Pier",
                    temporal_scope="2033-03",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="operating_cash.march",
            ),
        ),
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "Saffron Pier's actual operating cash for March 2033 is "
            "GBP 2,735.91."
        ),
        evidence=run.freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {handle.evidence_id}


def test_fiscal_year_and_slash_date_are_not_bare_quantities() -> None:
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "Reporting periods are FY 2026, fiscal year 2033, and 2033/03/15."
        ),
        evidence=AttributionRun.open(
            run_id="run-calendar-variants",
            session_id="session-a",
        ).freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


def test_spelled_out_quarter_and_year_are_not_bare_quantities() -> None:
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "The comparison covers the first quarter of 2032, "
            "second quarter 2033, 3rd quarter of 2034, and fourth quarter 2035."
        ),
        evidence=AttributionRun.open(
            run_id="run-spelled-quarter-variants",
            session_id="session-a",
        ).freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


def test_repeated_undeclared_rounded_currency_copies_remain_visible() -> None:
    run = AttributionRun.open(run_id="run-rounded", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="4,779.92 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"月均 [value:{handle.alias}]。"
            "后文按月均 4,780 HKD 制定预算。摘要再写约 4.8K HKD。"
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "月均 4,779.92 HKD。后文按月均 4,780 HKD 制定预算。"
        "摘要再写约 4.8K HKD。"
    )
    assert len(compiled.attribution.citation_groups) == 1
    assert len(
        [
            issue
            for issue in compiled.attribution.issues
            if issue.code == "BARE_QUANTITY"
        ]
    ) == 2


def test_ambiguous_repeated_amount_remains_unbound() -> None:
    run = AttributionRun.open(run_id="run-ambiguous", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=label,
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator=locator,
            )
            for label, locator in (("Dining", "dining"), ("Travel", "travel"))
        ],
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"餐饮 [value:{handles[0].alias}]，旅行 [value:{handles[1].alias}]。"  # noqa: RUF001
            "后文只写 HKD 100.00。"
        ),
        evidence=run.freeze(),
    )

    assert (
        len(
            [
                issue
                for issue in compiled.attribution.issues
                if issue.code == "BARE_QUANTITY"
            ]
        )
        == 1
    )


def test_answer_span_uses_exact_utf8_offsets_and_round_trips_multilingual_text() -> (
    None
):
    run = AttributionRun.open(run_id="run-utf8", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="本月支出",
                display_value="HKD 40,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("40000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07",
                ),
                source_revision="ledger-v8",
                locator="transactions/2026-07/expense-total",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=f"  本月支出为 [value:{handle.alias}]。",
        evidence=run.freeze(),
    )

    claim = compiled.attribution.claims[0]
    span = compiled.attribution.answer_spans[0]
    assert claim.claim_text == "本月支出为 HKD 40,000.00。"
    assert span.quote == claim.claim_text
    assert span.start.utf8_offset == 0
    assert span.end.utf8_offset == len("。".encode())


def test_causal_sentence_has_atomic_claims_and_one_sentence_citation() -> None:
    run = AttributionRun.open(run_id="run-atomic", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="本月支出",
                display_value="HKD 40,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("40000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v8",
                locator="transactions/2026-07/expense-total",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"本月支出为 [value:{handle.alias}]，因此现金流压力比上月明显增加。"  # noqa: RUF001
        ),
        evidence=run.freeze(),
    )

    assert [claim.claim_text for claim in compiled.attribution.claims] == [
        "本月支出为 HKD 40,000.00，",  # noqa: RUF001
        "因此现金流压力比上月明显增加。",
    ]
    paragraph = compiled.document.blocks[0]
    assert [inline.type for inline in paragraph.inlines][-1] == "terminal_citation"
    assert compiled.attribution.edges[0].relation == "supports"
    assert compiled.attribution.assessments[0].status == "verified_direct"
    assert compiled.attribution.assessments[1].status == "unsupported"
    group = compiled.attribution.citation_groups[0]
    assert group.claim_ids == tuple(
        claim.claim_id for claim in compiled.attribution.claims
    )
    assert group.edge_ids == (compiled.attribution.edges[0].edge_id,)
    assert compiled.attribution.sentence_spans[0].quote == (
        "本月支出为 HKD 40,000.00，因此现金流压力比上月明显增加。"  # noqa: RUF001
    )


def test_citation_only_claim_is_pending_semantic_support_not_verified() -> None:
    run = AttributionRun.open(run_id="run-citation", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=f"现金流压力明显增加。[cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert compiled.attribution.edges[0].relation == "insufficient"
    assert compiled.attribution.assessments[0].status == "unverifiable"
    assert compiled.attribution.assessments[0].reason_codes == (
        "SEMANTIC_CHECK_PENDING",
    )


def test_opaque_calculation_is_not_labeled_verified_derived() -> None:
    run = AttributionRun.open(run_id="run-opaque", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="observation",
                label="Projected runway",
                display_value="12 months",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("12"),
                    dimension="duration",
                    canonical_unit="month",
                ),
                source_revision="quant-v2",
                locator="metrics/runway",
                metadata={"calculation_method": "opaque-provider-computation"},
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=f"Projected runway is [value:{handle.alias}].",
        evidence=run.freeze(),
    )

    assert compiled.attribution.edges[0].relation == "insufficient"
    assert compiled.attribution.assessments[0].status == "unverifiable"
    assert compiled.attribution.assessments[0].reason_codes == ("OPAQUE_DERIVATION",)


def test_resolved_decimal_derivation_compiles_and_validates_as_verified() -> None:
    run = AttributionRun.open(run_id="run-derived", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-derive",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Assets",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v9",
                locator="balance.assets",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Liabilities",
                display_value="HKD 20.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v9",
                locator="balance.liabilities",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Net worth",
                display_value="HKD 80.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("80.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="calc-v1",
                locator="balance.net_worth",
                derivation=EvidenceDerivationDraft(
                    expression="x0 - x1",
                    inputs=(
                        EvidenceDerivationInput(locator="balance.assets"),
                        EvidenceDerivationInput(locator="balance.liabilities"),
                    ),
                ),
            ),
        ],
    )

    snapshot = run.freeze()
    compiled = AnswerAttributor.compile(
        raw_markdown=f"Net worth is [value:{handles[2].alias}].",
        evidence=snapshot,
    )
    report = GuardianAgent().validate(compiled)

    assert len(snapshot.formulas) == 1
    assert snapshot.formulas[0].input_evidence_ids == (
        handles[0].evidence_id,
        handles[1].evidence_id,
    )
    assert compiled.attribution.edges[0].support_mode == "derived"
    assert compiled.attribution.assessments[0].status == "verified_derived"
    assert report.is_valid is True, report.issues
    assert report.checked_formula_count == 1

    joint = AnswerAttributor.compile(
        raw_markdown=(
            f"Net worth [value:{handles[2].alias}] uses assets "
            f"[value:{handles[0].alias}]."
        ),
        evidence=snapshot,
    )
    joint_report = GuardianAgent().validate(joint)
    assert joint.attribution.edges[0].support_mode == "derived"
    assert joint.attribution.assessments[0].status == "verified_derived"
    assert joint_report.is_valid is True, joint_report.issues


def test_cross_turn_calculation_import_brings_formula_dependency_closure() -> None:
    origin = AttributionRun.open(run_id="run-origin", session_id="session-a")
    handles = origin.ingest_tool_result(
        call_id="call-derive",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Assets",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v9",
                locator="balance.assets",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Double assets",
                display_value="HKD 200.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("200.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="calc-v1",
                locator="balance.double_assets",
                derivation=EvidenceDerivationDraft(
                    expression="x0 * 2",
                    inputs=(EvidenceDerivationInput(locator="balance.assets"),),
                ),
            ),
        ],
    )
    target = AttributionRun.open(run_id="run-target", session_id="session-a")

    imported = target.import_snapshot(
        origin.freeze(),
        evidence_ids=(handles[1].evidence_id,),
    )
    snapshot = target.freeze()
    answer = AnswerAttributor.compile(
        raw_markdown=f"Double assets are [value:{imported[0].alias}].",
        evidence=snapshot,
    )

    assert len(imported) == 1
    assert {item.evidence_id for item in snapshot.evidence} == {
        handles[0].evidence_id,
        handles[1].evidence_id,
    }
    assert snapshot.formulas[0].input_evidence_ids == (handles[0].evidence_id,)
    assert GuardianAgent().validate(answer).is_valid is True


def test_terminal_citations_are_prose_only_and_precede_hard_breaks() -> None:
    run = AttributionRun.open(run_id="run-layout", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-layout",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="balance",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"## 4. Heading — [value:{handle.alias}] (7 月 9 日) "
            f"[cite:{handle.alias}]\n\n"
            f"First [value:{handle.alias}].  \nSecond line.\n\n"
            f"| Amount |\n| --- |\n| [value:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    heading = answer.document.blocks[0]
    paragraph = answer.document.blocks[1]
    table = answer.document.blocks[2]
    heading_evidence = [
        inline for inline in heading.inlines if inline.type == "evidence_value"
    ]
    assert len(heading_evidence) == 1
    assert heading_evidence[0].evidence_id == handle.evidence_id
    assert heading_evidence[0].claim_id in {
        claim.claim_id for claim in answer.attribution.claims
    }
    assert all(inline.type != "terminal_citation" for inline in heading.inlines)
    assert all(issue.code != "BARE_QUANTITY" for issue in answer.attribution.issues)
    guardian_report = GuardianAgent().validate(answer)
    assert all(issue.code != "BARE_QUANTITY" for issue in guardian_report.issues)
    paragraph_types = [inline.type for inline in paragraph.inlines]
    assert paragraph_types.index("terminal_citation") < paragraph_types.index(
        "hard_break"
    )
    table_inlines = [
        inline for row in table.rows for cell in row for inline in cell.inlines
    ]
    assert any(inline.type == "evidence_value" for inline in table_inlines)
    assert all(inline.type != "terminal_citation" for inline in table_inlines)


def test_cjk_sentences_get_one_group_each_and_deduplicate_evidence() -> None:
    run = AttributionRun.open(run_id="run-cjk", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-cjk",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spend",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"支出是 [value:{handle.alias}]。[cite:{handle.alias}]"
            f"余额也是 [value:{handle.alias}]。"
        ),
        evidence=run.freeze(),
    )

    assert len(answer.attribution.citation_groups) == 2
    edge_by_id = {edge.edge_id: edge for edge in answer.attribution.edges}
    assert all(
        {
            binding.evidence_id
            for edge_id in group.edge_ids
            for binding in edge_by_id[edge_id].bindings
        }
        == {handle.evidence_id}
        for group in answer.attribution.citation_groups
    )
    assert [span.quote for span in answer.attribution.sentence_spans] == [
        "支出是 HKD 10.00。",
        "余额也是 HKD 10.00。",
    ]


def test_citation_after_cjk_sentence_and_whitespace_binds_to_previous_claim() -> None:
    run = AttributionRun.open(run_id="run-cjk-space", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-cjk-space",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spend",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"这是结论。 [cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "这是结论。"
    assert len(answer.attribution.claims) == 1
    assert len(answer.attribution.citation_groups) == 1
    assert answer.attribution.sentence_spans[0].quote == "这是结论。"


def test_citation_after_hard_break_binds_before_break() -> None:
    run = AttributionRun.open(run_id="run-hard-break-cite", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-hard-break-cite",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出趋势",
                display_value="支出趋势稳定",
                source_revision="ledger-v1",
                locator="spending/trend",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"支出趋势保持稳定。  \n[cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    paragraph = answer.document.blocks[0]
    inline_types = [inline.type for inline in paragraph.inlines]
    assert inline_types.index("terminal_citation") < inline_types.index("hard_break")
    assert len(answer.attribution.claims) == 1
    assert len(answer.attribution.citation_groups) == 1
    assert not [
        issue
        for issue in answer.attribution.issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert GuardianAgent().validate(answer).is_valid is True


def test_standalone_citation_paragraph_is_warning_not_turn_failure() -> None:
    run = AttributionRun.open(run_id="run-detached-cite", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-detached-cite",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出趋势",
                display_value="支出趋势稳定",
                source_revision="ledger-v1",
                locator="spending/trend",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"支出趋势保持稳定。\n\n[cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "支出趋势保持稳定。"
    assert len(answer.document.blocks) == 1
    detached = [
        issue
        for issue in answer.attribution.issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert len(detached) == 1
    assert detached[0].severity == "warning"
    assert GuardianAgent().validate(answer).is_valid is True


def test_model_draft_withholds_value_marker_without_claim_local_anchor() -> None:
    run = AttributionRun.open(run_id="run-detached-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-detached-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=f"支出是 10.00 HKD。\n\n[value:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "支出是 10.00 HKD。"
    assert len(answer.document.blocks) == 1
    assert answer.attribution.evidence == ()
    assert {issue.code for issue in answer.attribution.issues} == {
        "BARE_QUANTITY",
        "DETACHED_VALUE_MARKER",
    }


def test_model_draft_preserves_value_only_table_cell_structural_anchor() -> None:
    run = AttributionRun.open(run_id="run-table-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-table-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=(
            "| 指标 | 数值 |\n"
            "|---|---:|\n"
            f"| 支出 | [value:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    table = answer.document.blocks[0]
    assert table.type == "table"
    assert any(
        inline.type == "evidence_value"
        for row in table.rows
        for cell in row
        for inline in cell.inlines
    )
    assert "DETACHED_VALUE_MARKER" not in {
        issue.code for issue in answer.attribution.issues
    }


def test_model_draft_preserves_a_value_only_direct_answer() -> None:
    run = AttributionRun.open(run_id="run-direct-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-direct-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=f"[value:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "HKD 10.00"
    assert len(answer.attribution.claims) == 1
    assert len(answer.attribution.edges) == 1
    assert not answer.attribution.issues


def test_model_draft_omits_detached_value_only_list_item() -> None:
    run = AttributionRun.open(run_id="run-list-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-list-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=f"总结。\n\n- [value:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "总结。"
    assert [block.type for block in answer.document.blocks] == ["paragraph"]
    assert "DETACHED_VALUE_MARKER" in {
        issue.code for issue in answer.attribution.issues
    }


def test_model_draft_preserves_date_anchored_list_value() -> None:
    run = AttributionRun.open(run_id="run-list-date-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-list-date-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="7/27 支出",
                display_value="HKD 186.40",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("186.40"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07-27",
                ),
                source_revision="ledger-v1",
                locator="spending/2026-07-27",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=f"每日节奏\n\n- 7/27：[value:{handle.alias}]",  # noqa: RUF001
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "每日节奏\n\n7/27：HKD 186.40"  # noqa: RUF001
    assert len(answer.attribution.edges) == 1
    assert "DETACHED_VALUE_MARKER" not in {
        issue.code for issue in answer.attribution.issues
    }


def test_citation_only_table_cell_is_warning_not_atomic_claim() -> None:
    run = AttributionRun.open(run_id="run-table-detached-cite", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-table-detached-cite",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| 指标 | 数值 | 来源 |\n"
            "|---|---:|---|\n"
            f"| 支出 | [value:{handle.alias}] | [cite:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    assert len(answer.attribution.claims) == 1
    detached = [
        issue
        for issue in answer.attribution.issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert len(detached) == 1
    assert detached[0].severity == "warning"
    assert GuardianAgent().validate(answer).is_valid is True


def test_compiler_materializes_unique_cited_arithmetic_as_formula_evidence() -> None:
    run = AttributionRun.open(run_id="run-auto-formula", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-auto-formula",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Gross spend",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="gross",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Travel spend",
                display_value="HKD 20.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="travel",
            ),
        ],
    )

    answer = AnswerAttributor.compile(
        raw_markdown=(
            "扣除旅行后的支出为 HKD 80.00。"
            f"[cite:{handles[0].alias},{handles[1].alias}]"
        ),
        evidence=run.freeze(),
    )
    report = GuardianAgent().validate(answer)

    assert answer.document.plain_text == "扣除旅行后的支出为 HKD 80.00。"
    assert len(answer.attribution.formulas) == 1
    assert answer.attribution.formulas[0].expression == "x0 - x1"
    assert answer.attribution.assessments[0].status == "verified_derived"
    assert not [
        issue for issue in answer.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    assert report.is_valid is True, report.issues


def test_headings_table_headers_and_month_axes_are_not_claims() -> None:
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "## 1. 月度趋势\n\n"
            "| 月份 | 支出 |\n"
            "|---|---|\n"
            "| 4 月 | HKD 100 |\n"
            "| 5 月 | HKD 120 |"
        ),
        evidence=AttributionRun.open(
            run_id="run-structural", session_id="session-a"
        ).freeze(),
    )

    assert [claim.claim_text for claim in answer.attribution.claims] == [
        "HKD 100",
        "HKD 120",
    ]
    bare_surfaces = [
        issue.message
        for issue in answer.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]
    assert all("4" not in message and "5" not in message for message in bare_surfaces)


def test_guardian_uses_claim_spans_instead_of_reparsing_layout_ordinals() -> None:
    run = AttributionRun.open(
        run_id="run-structural-ordinal",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-income",
        tool_name="quant_get_income",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Income",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="income-v1",
                locator="income.total",
            )
        ],
    )[0]

    attributed = AnswerAttributor.compile(
        raw_markdown=(
            "**1. Income summary**\n"
            f"Income was [value:{handle.alias}]."
        ),
        evidence=run.freeze(),
    )
    guardian = GuardianAgent().validate(attributed)

    assert all(issue.code != "BARE_QUANTITY" for issue in guardian.issues)
    assert guardian.is_valid is True

    unsupported = AnswerAttributor.compile(
        raw_markdown="**1. Income summary**\nIncome was HKD 99.00.",
        evidence=AttributionRun.open(
            run_id="run-structural-ordinal-unsupported",
            session_id="session-a",
        ).freeze(),
    )
    unsupported_guardian = GuardianAgent().validate(unsupported)
    bare_messages = [
        issue.message
        for issue in unsupported_guardian.issues
        if issue.code == "BARE_QUANTITY"
    ]

    assert bare_messages == [
        "Visible quantity 'HKD 99.00' is not owned by an evidence_value node."
    ]


def test_transaction_table_rank_date_and_card_last4_are_not_bare_quantities() -> None:
    run = AttributionRun.open(
        run_id="run-transaction-table",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-transaction",
        tool_name="ledger_transactions_query",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Kiona Birdie dinner",
                display_value="HKD 1,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("1000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="items.0.amount",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| # | 日期 | 描述 | 金额 | 账户 |\n"
            "|---:|---|---|---:|---|\n"
            "| 1 | 2026-07-05 | Kiona Birdie 晚餐 | "
            f"[value:{handle.alias}] | HSBC Mastercard ···3197[cite:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    assert all(issue.code != "BARE_QUANTITY" for issue in answer.attribution.issues)
