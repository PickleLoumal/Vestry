"""Installment inventory uses the canonical plan list, not due occurrences."""

from datetime import date

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_tools_registry_golden import _build_registry
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.handlers import ledger_reads
from vestry.orchestrator.tools.model_projection import project_installments_for_model


def plan(status):
    completed = status == "completed"
    return {
        "id": status,
        "name": f"Plan  18 {status}",
        "amount_basis": "principal_total",
        "amount": 100.0,
        "fee_basis": "none",
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 1,
        "installments_paid": int(completed),
        "repayment_total": 100.0,
        "principal_total": 100.0,
        "fee_total": 0.0,
        "fee_per_period": 0.0,
        "regular_payment_amount": 100.0,
        "final_payment_amount": None if status == "needs_repair" else 100.0,
        "paid_amount": 100.0 if completed else 0.0,
        "remaining_amount": 0.0 if completed else 100.0,
        "start_date": "2029-01-01",
        "next_due_date": "2029-01-01" if status in ("active", "needs_repair") else None,
        "account_id": "card",
        "progress_basis": "historical_reported",
        "contract_version": 3,
        "status": status,
        "auto_post": False,
        "exclude_from_budget": False,
        "exclude_from_ei": False,
        "schedule": []
        if status == "needs_repair"
        else [
            {
                "sequence": 1,
                "due_date": "2029-01-01",
                "total": 100.0,
                "principal": 100.0,
                "fee": 0.0,
                "currency": "HKD",
                "progress": "historical_reported" if completed else "scheduled",
            }
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments", [{}, {"active_only": False}, {"active_only": True}]
)
@pytest.mark.parametrize("empty", [False, True])
async def test_inventory_scope_and_evidence_survive_runtime(
    arguments, empty, monkeypatch
):
    rows = (
        []
        if empty
        else [plan(s) for s in ("active", "completed", "cancelled", "needs_repair")]
    )
    calls = []

    class Repository:
        async def list(self, *, active_only):
            calls.append(active_only)
            return [r for r in rows if not active_only or r["status"] == "active"]

        async def resolved_ledger_id(self):
            return "current-ledger"

    service = LedgerReadService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        installment_repo=Repository(),
        today_provider=lambda: date(2026, 10, 4),
    )
    monkeypatch.setattr(ledger_reads, "LedgerReadService", lambda **_kwargs: service)
    registry = _build_registry()
    tool = next(t for t in registry.tool_defs if t.name == "ledger_installments_read")
    assert tool.catalog.exposure == "searchable"
    attribution = AttributionRun.open(run_id="inventory", session_id="inventory")
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler},
        tool_defs=(tool,),
        attribution_run=attribution,
    )
    result = (await handlers[tool.name](arguments, call_id="plans")).public_payload()
    active_only = arguments.get("active_only", False)
    expected = [r for r in rows if not active_only or r["status"] == "active"]
    assert calls == [active_only]
    assert result["total"] == len(expected)
    assert result["query_scope"]["ledger_id"] == "current-ledger"
    assert result["query_scope"]["active_only"] == active_only
    assert "horizon_date" not in result["query_scope"]
    assert [r["name"] for r in result["items"]] == [r["name"] for r in expected]
    assert [r["schedule"] for r in result["items"]] == [r["schedule"] for r in expected]
    view = project_installments_for_model(result)
    assert len(view["items"]) == len(expected)
    assert view["total"]["ref"]
    for row, original in zip(view["items"], expected, strict=True):
        assert row["name"]["value"] == original["name"]
        assert row["name"]["citation_marker"]
        assert row["remaining_schedule_amount"]["value_marker"]
        assert row["schedule_status"]["value"] == original["status"]
        assert row["progress_basis"] == original["progress_basis"]
        assert "paid_amount" not in row
        assert "installments_paid" not in row
        assert "schedule" not in row
    for index, original in enumerate(expected):
        assert result["items"][index]["paid_amount"] == original["paid_amount"]
        assert (
            result["items"][index]["installments_paid"] == original["installments_paid"]
        )
    assert all(e.source_span_ids for e in attribution.freeze().evidence)


def test_installment_amounts_combine_with_counts_and_final_payment():
    from vestry.agents.ledger.evidence import extract_installments_read_evidence
    from vestry.attribution.formula_semantics import (
        infer_formula_quantity_signature,
        quantity_signature,
    )
    from vestry.attribution.tool_evidence import observation_to_evidence

    observations = extract_installments_read_evidence(
        {"total": 1, "items": [plan("active")]}
    )
    signatures = {
        item.locator.rsplit(".", 1)[-1]: quantity_signature(
            observation_to_evidence(item, source_revision="inventory").quantity
        )
        for item in observations
        if item.numeric_value is not None
    }
    remaining = infer_formula_quantity_signature(
        "x0-x1", (signatures["installments_total"], signatures["installments_paid"])
    )
    for field in ("fee_per_period", "regular_payment_amount"):
        rate = signatures[field]
        assert rate[3] is None
        assert infer_formula_quantity_signature("x0*x1", (rate, remaining))[:4] == (
            "currency",
            "HKD",
            "HKD",
            None,
        )
        assert infer_formula_quantity_signature("x0*2", (rate,))[:4] == rate[:4]
    assert infer_formula_quantity_signature(
        "x0*(x1-1)+x2",
        (
            signatures["regular_payment_amount"],
            remaining,
            signatures["final_payment_amount"],
        ),
    )[:4] == ("currency", "HKD", "HKD", None)


def test_payment_occurrence_fee_scales_by_remaining_count():
    from vestry.agents.ledger.evidence import extract_upcoming_payments_read_evidence
    from vestry.attribution.formula_semantics import (
        infer_formula_quantity_signature,
        quantity_signature,
    )
    from vestry.attribution.tool_evidence import observation_to_evidence

    payload = {
        "obligations": [
            {
                "source_type": "installment",
                "source_id": "plan-1",
                "occurrence_key": "plan-1:5",
                "name": "Plan",
                "currency": "HKD",
                "account_id": "card",
                "account_name": "Card",
                "amount": "502.27",
                "payment_effect": "debt_charge",
                "due_date": "2026-10-18",
                "detail_snapshot": {"fee_per_period": "8.30", "remaining_payments": 2},
            }
        ],
        "query_scope": {"as_of": "2026-10-05"},
    }
    signatures = {
        item.locator.rsplit(".", 1)[-1]: quantity_signature(
            observation_to_evidence(item, source_revision="payment").quantity
        )
        for item in extract_upcoming_payments_read_evidence(payload)
        if item.numeric_value is not None
    }
    assert infer_formula_quantity_signature(
        "x0*x1", (signatures["fee_per_period"], signatures["remaining_payments"])
    )[:4] == ("currency", "HKD", "HKD", None)
