from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution import AnswerAttributor
from vestry.attribution.contracts import (
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.attribution.run import (
    AttributionRun,
    DerivationResolutionError,
    EvidenceIdentityConflict,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observation_to_evidence,
    source_revision_for_tool_result,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.evidence import _attach_evidence


def test_extracted_currency_value_becomes_exact_typed_evidence() -> None:
    # The display's rendered precision is the committed evidence granularity:
    # a pure rounding difference (here float noise) resolves to the displayed
    # value so Guardian's exact display==identity check holds by construction.
    draft = observation_to_evidence(
        EvidenceObservation(
            source="quant",
            kind="observation",
            label="Net Worth",
            display_value="HKD 0.30",
            numeric_value=Decimal("0.30000000000000004"),
            unit="currency",
            currency="HKD",
            locator="balance.net_worth",
            api_endpoint="ledger_sql/get_net_worth",
            scope="user_financial",
        ),
        source_revision="sha256:" + "a" * 64,
    )

    assert draft.quantity is not None
    assert draft.quantity.decimal_value == Decimal("0.30")
    assert draft.quantity.dimension == "currency"
    assert draft.quantity.currency == "HKD"
    assert draft.locator == "balance.net_worth"
    assert draft.metadata["scope"] == "user_financial"
    assert "numeric_value" not in draft.model_dump(mode="json")


def test_display_identity_gap_beyond_rounding_is_not_reconciled() -> None:
    # A wrong-scale display (ratio rendered as a percentage) is a genuine
    # extractor bug: the identity must stay untouched so Guardian fails
    # closed instead of silently adopting an unproven number.
    draft = observation_to_evidence(
        EvidenceObservation(
            source="calc",
            kind="ratio",
            label="Concentration Ratio",
            display_value="15.3%",
            numeric_value=Decimal("0.153"),
            unit="percent",
            locator="risk.concentration_ratio",
        ),
        source_revision="sha256:" + "b" * 64,
    )

    assert draft.quantity is not None
    assert draft.quantity.decimal_value == Decimal("0.153")


def test_extracted_value_requires_a_provenance_locator() -> None:
    with pytest.raises(ValueError, match="locator"):
        EvidenceObservation(
            source="quant",
            kind="metric",
            label="Unlocated",
            display_value="1",
            numeric_value=Decimal(1),
            locator="",
        )


def test_observation_rejects_binary_float_as_quantity_identity() -> None:
    with pytest.raises(ValueError, match="numeric_value"):
        EvidenceObservation(
            source="calc",
            kind="observation",
            label="Unsafe float",
            display_value="0.1",
            numeric_value=0.1,
            locator="result.value",
        )


def test_opaque_computation_is_not_promoted_to_verified_calculation() -> None:
    draft = observation_to_evidence(
        EvidenceObservation(
            source="calc",
            kind="derived",
            label="Projected balance",
            display_value="HKD 120.00",
            numeric_value=Decimal("120.00"),
            unit="currency",
            currency="HKD",
            locator="projection.balance",
            calculation_method="Projection engine output",
        ),
        source_revision="projection-r1",
    )

    assert draft.kind == "observation"
    assert draft.metadata["calculation_method"] == "Projection engine output"
    assert "formula_id" not in draft.metadata


def test_unresolvable_derivation_is_rejected_without_partial_run_mutation() -> None:
    run = AttributionRun.open(run_id="run-derive", session_id="session-tool")
    output = EvidenceDraft(
        source="calc",
        kind="calculation",
        label="Net worth",
        display_value="HKD 80.00",
        quantity={
            "decimal_value": Decimal("80.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="calc-v1",
        locator="balance.net_worth",
        derivation=EvidenceDerivationDraft(
            expression="x0 - x1",
            inputs=(
                EvidenceDerivationInput(locator="balance.assets"),
                EvidenceDerivationInput(locator="balance.liabilities"),
            ),
        ),
    )

    with pytest.raises(DerivationResolutionError, match=r"balance\.assets"):
        run.ingest_tool_result(
            call_id="call-derive",
            tool_name="quant",
            drafts=[output],
        )

    assert run.freeze().evidence == ()
    assert run.freeze().formulas == ()


def test_formula_requires_explicit_comparison_for_mixed_analysis_scopes() -> None:
    run = AttributionRun.open(run_id="run-scope", session_id="session-tool")

    def scoped_draft(label: str, locator: str, fingerprint: str) -> EvidenceDraft:
        return EvidenceDraft(
            source="quant",
            kind="observation",
            label=label,
            display_value="HKD 10.00",
            quantity={
                "decimal_value": Decimal("10.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            source_revision="ledger-v1",
            locator=locator,
            metadata={"scope_fingerprint": fingerprint},
        )

    (first,) = run.ingest_tool_result(
        call_id="call-first",
        tool_name="quant_deep_scan",
        drafts=[scoped_draft("First", "metrics.first", "scope-a")],
    )
    (second,) = run.ingest_tool_result(
        call_id="call-second",
        tool_name="quant_deep_scan",
        drafts=[scoped_draft("Second", "metrics.second", "scope-b")],
    )
    output = EvidenceDraft(
        source="calc",
        kind="calculation",
        label="Difference",
        display_value="HKD 0.00",
        quantity={
            "decimal_value": Decimal("0.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="calc-v1",
        locator="results.0.computed",
        derivation=EvidenceDerivationDraft(
            expression="x0 - x1",
            inputs=(
                EvidenceDerivationInput(alias=first.alias),
                EvidenceDerivationInput(alias=second.alias),
            ),
        ),
    )

    with pytest.raises(DerivationResolutionError, match="multiple financial"):
        run.ingest_tool_result(
            call_id="call-formula",
            tool_name="quant_eval_formula",
            drafts=[output],
        )

    run.ingest_tool_result(
        call_id="call-comparison",
        tool_name="quant_eval_formula",
        drafts=[
            output.model_copy(
                update={"metadata": {"scope_relation": "comparison"}}
            )
        ],
    )
    assert len(run.freeze().formulas) == 1


def test_formula_tool_retains_expression_without_claiming_resolved_inputs() -> None:
    output = _attach_evidence(
        "quant_eval_formula",
        {
            "results": [
                {
                    "ok": True,
                    "formula": "net_worth - total_liabilities",
                    "computed": "80.00",
                }
            ]
        },
    )

    draft = output["evidence"][0]
    assert draft["kind"] == "observation"
    assert draft["metadata"]["unresolved_derivation"] == {
        "expression": "net_worth - total_liabilities",
        "evaluator_version": "decimal-expression-v1",
        "input_names": ["net_worth", "total_liabilities"],
        "unresolved_reason": "input_evidence_not_materialized",
    }


@pytest.mark.asyncio
async def test_formula_tool_materializes_ledger_inputs_and_verified_formula() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "200.00",
                "total_liabilities": "100.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "50.00"},
            }

    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Liquid share",
                "formula": "liquid_assets / net_worth * 100",
                "unit": "percentage",
            }
        ],
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    run = AttributionRun.open(run_id="run-formula", session_id="session-tool")
    handles = run.ingest_tool_result(
        call_id="call-formula",
        tool_name="quant_eval_formula",
        drafts=drafts,
    )
    snapshot = run.freeze()

    assert [item.source for item in snapshot.evidence] == [
        "ledger",
        "ledger",
        "calc",
    ]
    assert snapshot.evidence[-1].quantity is not None
    assert snapshot.evidence[-1].quantity.decimal_value == Decimal("50.00")
    assert snapshot.evidence[-1].quantity.canonical_unit == "percent"
    assert snapshot.formulas[0].expression == "x0 / x1 * 100"
    assert snapshot.formulas[0].input_evidence_ids == (
        handles[0].evidence_id,
        handles[1].evidence_id,
    )
    assert snapshot.formulas[0].output_evidence_id == handles[2].evidence_id


@pytest.mark.asyncio
async def test_formula_tool_resolves_external_input_by_current_evidence_alias() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "100.00",
                "total_liabilities": "0.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "100.00"},
            }

    run = AttributionRun.open(run_id="run-external", session_id="session-tool")
    input_handle = run.ingest_tool_result(
        call_id="call-expense",
        tool_name="quant_get_expenses",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Total expense",
                display_value="HKD 900.00",
                quantity={
                    "decimal_value": Decimal("900.00"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="expense-v1",
                locator="expenses.total",
            )
        ],
    )[0]
    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Daily expense",
                "formula": "total_expense / 30",
                "unit": "currency",
                "currency": "HKD",
            }
        ],
        extra_context={
            "total_expense": {
                "value": "900.00",
                "evidence_alias": input_handle.alias,
            }
        },
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    output_handle = run.ingest_tool_result(
        call_id="call-daily",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in attached["evidence"]
        ],
    )[0]
    snapshot = run.freeze()

    assert snapshot.formulas[0].input_evidence_ids == (input_handle.evidence_id,)
    assert snapshot.formulas[0].output_evidence_id == output_handle.evidence_id
    assert snapshot.evidence[-1].quantity is not None
    assert snapshot.evidence[-1].quantity.decimal_value == Decimal("30.00")


@pytest.mark.asyncio
async def test_growth_batch_survives_evidence_and_guardian_pipeline() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "250826.97",
                "total_assets": "350826.97",
                "total_liabilities": "100000.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "312765.38"},
            }

    run = AttributionRun.open(run_id="run-growth", session_id="session-growth")
    names_and_values = (
        ("q1_income", "126000.00"),
        ("q2_income", "143000.00"),
        ("q1_expense", "101285.41"),
        ("q2_expense", "114483.76"),
    )
    input_handles = run.ingest_tool_result(
        call_id="call-quarterly-inputs",
        tool_name="quant_get_cashflow",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=name,
                display_value=f"HKD {Decimal(value):,.2f}",
                quantity={
                    "decimal_value": Decimal(value),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="quarterly-v1",
                locator=f"quarterly.{name}",
            )
            for name, value in names_and_values
        ],
    )
    extra_context = {
        name: {"value": value, "evidence_alias": handle.alias}
        for (name, value), handle in zip(
            names_and_values,
            input_handles,
            strict=True,
        )
    }
    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Income growth",
                "formula": "(q2_income - q1_income) / q1_income * 100",
                "unit": "percentage",
            },
            {
                "label": "Expense growth",
                "formula": "(q2_expense - q1_expense) / q1_expense * 100",
                "unit": "percentage",
            },
            {
                "label": "Income gain absorbed by spending",
                "formula": (
                    "(q2_expense - q1_expense) / "
                    "(q2_income - q1_income) * 100"
                ),
                "unit": "percentage",
            },
            {
                "label": "Q2 net savings",
                "formula": "q2_income - q2_expense",
                "unit": "currency",
                "currency": "HKD",
            },
            {
                "label": "Net savings improvement",
                "formula": (
                    "(q2_income - q2_expense) - (q1_income - q1_expense)"
                ),
                "unit": "currency",
                "currency": "HKD",
            },
        ],
        extra_context=extra_context,
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    output_handles = run.ingest_tool_result(
        call_id="call-growth-formulas",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in attached["evidence"]
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown="; ".join(
            f"结果 [value:{handle.alias}]" for handle in output_handles
        ),
        evidence=run.freeze(),
    )

    report = GuardianAgent().validate(answer)

    assert len(answer.attribution.formulas) == 5
    assert report.is_valid is True, report.issues
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in {
        issue.code for issue in report.issues
    }


@pytest.mark.asyncio
async def test_formula_tool_rejects_unattributed_extra_context_number() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "100.00",
                "total_liabilities": "0.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "100.00"},
            }

    with pytest.raises(ValueError, match="evidence_alias"):
        await quant_eval_formula_impl(
            SimpleNamespace(sql_repo=_Repo()),
            formulas=[{"formula": "total_expense / 30"}],
            extra_context={"total_expense": 900},
        )


@pytest.mark.asyncio
async def test_formula_tool_withholds_dimensionally_invalid_result_evidence() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "100.00",
                "total_liabilities": "0.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "100.00"},
            }

    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Invalid savings projection",
                "formula": "expense / 21 * 31 - 16000",
                "unit": "currency",
                "currency": "HKD",
            },
            {
                "label": "Evidence-backed savings projection",
                "formula": "expense / 21 * 31 - budget",
                "unit": "currency",
                "currency": "HKD",
            },
        ],
        extra_context={
            "expense": {
                "value": "900.00",
                "evidence_alias": "e_11111111111111111111",
            },
            "budget": {
                "value": "16000.00",
                "evidence_alias": "e_22222222222222222222",
            },
        },
        _quantity_context={
            "expense": {
                "decimal_value": Decimal("900.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            "budget": {
                "decimal_value": Decimal("16000.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
        },
    )

    assert payload["results"][0]["ok"] is False
    assert (
        payload["results"][0]["error_code"]
        == "formula_quantity_identity_mismatch"
    )
    assert payload["results"][1]["ok"] is True
    attached = _attach_evidence("quant_eval_formula", payload)
    assert len(attached["evidence"]) == 1
    assert attached["evidence"][0]["label"] == "Evidence-backed savings projection"


def test_tool_extraction_publishes_only_drafts_with_deterministic_revision() -> None:
    payload = {"balance": {"currency": "HKD", "net_worth": "123.40"}}

    first = _attach_evidence("quant_get_balance", payload)
    second = _attach_evidence("quant_get_balance", payload)

    assert "facts" not in first
    assert first["evidence"] == second["evidence"]
    draft = first["evidence"][0]
    assert draft["quantity"]["decimal_value"] == "123.40"
    assert draft["quantity"]["currency"] == "HKD"
    assert draft["source_revision"].startswith("sha256:")
    assert "numeric_value" not in draft


def test_source_revision_ignores_presentation_only_summary_changes() -> None:
    first = source_revision_for_tool_result(
        tool_name="balance",
        payload={"balance": "100.00", "summary": "Loaded"},
    )
    second = source_revision_for_tool_result(
        tool_name="balance",
        payload={"balance": "100.00", "summary": "Balance loaded"},
    )

    assert first == second


def test_ledger_reads_keep_ledger_as_the_direct_evidence_source() -> None:
    output = _attach_evidence(
        "ledger_accounts_read",
        {
            "accounts": [
                {
                    "name": "Operating",
                    "currency_code": "HKD",
                    "current_balance": "100.00",
                }
            ]
        },
    )

    assert output["evidence"][0]["source"] == "ledger"
    assert len(output["evidence"][0]["metadata"]["source_content_hash"]) == 64
    assert (
        output["evidence"][0]["metadata"]["source_canonicalization_version"]
        == "tool-result-json-v1"
    )


def test_unresolvable_numeric_observation_is_not_exposed_to_citations() -> None:
    from vestry.orchestrator.tools import evidence as evidence_registry

    config = evidence_registry.ToolEvidenceConfig(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="calc",
                    kind="ratio",
                    label="Missing ratio",
                    display_value="42.0%",
                    numeric_value=Decimal("42.0"),
                    unit="percent",
                    locator="metrics.missing_ratio",
                )
            ],
        ),
    )
    previous = evidence_registry.TOOL_EVIDENCE_CONFIGS.get("__missing_proof__")
    evidence_registry.TOOL_EVIDENCE_CONFIGS["__missing_proof__"] = config
    try:
        output = evidence_registry._attach_evidence(
            "__missing_proof__",
            {"metrics": {}},
        )
    finally:
        if previous is None:
            evidence_registry.TOOL_EVIDENCE_CONFIGS.pop("__missing_proof__", None)
        else:
            evidence_registry.TOOL_EVIDENCE_CONFIGS["__missing_proof__"] = previous

    assert "evidence" not in output


def test_recent_spending_promotes_matched_transaction_count_to_evidence() -> None:
    output = _attach_evidence(
        "ledger_recent_spending_read",
        {
            "items": [],
            "total": 4,
            "limit": 20,
            "match": {
                "query": "Kiona",
                "matched_count": 4,
            },
            "currency_totals": [
                {"currency": "HKD", "amount": "2284.73", "count": 4}
            ],
            "period": {
                "mode": "recent",
                "start_date": None,
                "end_date": None,
                "timezone": "Asia/Hong_Kong",
            },
        },
    )

    count = next(
        item
        for item in output["evidence"]
        if item["locator"] == "match.matched_count"
    )
    assert count["display_value"] == "4"
    assert count["quantity"] == {
        "decimal_value": "4",
        "dimension": "count",
        "canonical_unit": "count",
        "currency": None,
        "per_unit": None,
        "temporal_scope": None,
        "entity_scope": "Kiona",
        "aggregation": None,
        "scenario_id": None,
        "measure": "transaction_count",
    }
    assert count["metadata"]["api_endpoint"] == (
        "GET /transactions/recent-spending"
    )


@pytest.mark.asyncio
async def test_runtime_handler_materializes_stable_evidence_without_value_dedupe() -> (
    None
):
    run = AttributionRun.open(run_id="run-tool", session_id="session-tool")
    draft_a = EvidenceDraft(
        source="quant",
        kind="fact",
        label="Opening balance",
        display_value="HKD 100.00",
        quantity={
            "decimal_value": Decimal("100.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="ledger-r7",
        locator="accounts.0.opening_balance",
        metadata={
            "source_content_hash": "a" * 64,
            "source_canonicalization_version": "tool-result-json-v1",
        },
    )
    draft_b = draft_a.model_copy(
        update={
            "label": "Closing balance",
            "locator": "accounts.0.closing_balance",
        }
    )

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Balances loaded",
            "evidence": [
                draft_a.model_dump(mode="json"),
                draft_b.model_dump(mode="json"),
            ],
        }

    snapshots = []

    async def _capture_snapshot(snapshot):
        snapshots.append(snapshot)

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"ledger_accounts_read": _handler},
        attribution_run=run,
        source_snapshot_sink=_capture_snapshot,
        snapshot_user_id="user-1",
        snapshot_ledger_id="ledger-1",
    )

    first = await handlers["ledger_accounts_read"]({}, call_id="call-7")
    retry = await handlers["ledger_accounts_read"]({}, call_id="call-7")
    other_call = await handlers["ledger_accounts_read"]({}, call_id="call-8")

    assert "facts" not in first
    assert len(first["evidence"]) == 2
    aliases = [entry["handle"]["alias"] for entry in first["evidence"]]
    assert len(set(aliases)) == 2
    assert all(alias.startswith("e_") for alias in aliases)
    assert [entry["handle"]["alias"] for entry in retry["evidence"]] == aliases
    assert [entry["item"]["evidence_id"] for entry in retry["evidence"]] == [
        entry["item"]["evidence_id"] for entry in first["evidence"]
    ]
    assert [entry["item"]["evidence_id"] for entry in other_call["evidence"]] != [
        entry["item"]["evidence_id"] for entry in first["evidence"]
    ]
    assert len(run.freeze().evidence) == 4
    assert "source_content_hash" not in first["evidence"][0]["item"]["metadata"]
    assert run.freeze().evidence[0].metadata["source_content_hash"] == "a" * 64
    assert [snapshot.call_id for snapshot in snapshots] == [
        "call-7",
        "call-7",
        "call-8",
    ]
    assert all(snapshot.run_id == "run-tool" for snapshot in snapshots)
    assert all(snapshot.ledger_id == "ledger-1" for snapshot in snapshots)
    assert snapshots[0].payload_hash == snapshots[1].payload_hash


@pytest.mark.asyncio
async def test_runtime_handler_links_artifact_to_materialized_evidence_sources() -> (
    None
):
    run = AttributionRun.open(run_id="run-artifact", session_id="session-tool")
    draft = EvidenceDraft(
        source="quant",
        kind="fact",
        label="Balance",
        display_value="HKD 100.00",
        source_revision="ledger-r7",
        locator="accounts.0.balance",
    )

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "evidence": [draft.model_dump(mode="json")],
            "_artifacts": [
                {
                    "artifact_id": "artifact-1",
                    "kind": "table",
                    "mime_type": "application/json",
                    "data": {"rows": []},
                    "source_ids": [],
                }
            ],
        }

    output = await build_runtime_tool_handlers(
        custom_tool_handlers={"quant_balance": _handler},
        attribution_run=run,
    )["quant_balance"]({}, call_id="call-artifact")

    source_id = run.freeze().evidence_spans[0].source_id
    assert output["_artifacts"][0]["source_ids"] == [source_id]


@pytest.mark.asyncio
async def test_runtime_handler_rejects_legacy_fact_output() -> None:
    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"facts": [{"id": "q_001"}]}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"legacy": _handler},
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )

    with pytest.raises(ValueError, match="legacy 'facts'"):
        await handlers["legacy"]({}, call_id="call")


@pytest.mark.asyncio
async def test_same_call_identity_rejects_changed_evidence_on_retry() -> None:
    revision = "revision-1"

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "evidence": [
                EvidenceDraft(
                    source="quant",
                    kind="fact",
                    label="Balance",
                    display_value="HKD 1.00",
                    source_revision=revision,
                    locator="balance.amount",
                ).model_dump(mode="json")
            ]
        }

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"balance": _handler},
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )
    await handlers["balance"]({}, call_id="same-call")
    revision = "revision-2"

    with pytest.raises(EvidenceIdentityConflict):
        await handlers["balance"]({}, call_id="same-call")


@pytest.mark.asyncio
async def test_runtime_tool_error_keeps_structured_detail() -> None:
    from vestry.onboarding.errors import InvalidStageDraftError

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        raise InvalidStageDraftError(
            "invalid",
            errors=[{"loc": ("field",), "msg": "bad", "type": "value_error"}],
        )

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"onboarding_stage_review": _handler},
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )
    output = await handlers["onboarding_stage_review"]({}, call_id="call")

    assert output["error"] is True
    assert output["error_detail"]["errors"][0]["loc"] == ["field"]
