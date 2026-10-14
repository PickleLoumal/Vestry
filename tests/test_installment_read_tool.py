"""Installment inventory uses the canonical plan list, not due occurrences."""

from datetime import date

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_tools_registry_golden import _build_registry
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.attribution.anchors import value_anchor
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
        "category_id": "cat",
        "tags": ["Fixed Expenses"],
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

    class Accounts:
        async def get_account_identities(self, account_ids):
            assert account_ids == (["card"] if rows else [])
            return [{"id": "card", "name": "Test Card", "card_last4": "1234"}]

    class Categories:
        async def list_categories(self, *, include_archived, include_stats):
            assert include_archived and not include_stats
            return [{"id": "cat", "full_path": "Shopping / Devices"}]

    service = LedgerReadService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        installment_repo=Repository(),
        account_repo=Accounts(),
        category_repo=Categories(),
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
    assert result["status_counts"] == {
        status: sum(row["status"] == status for row in expected)
        for status in ("active", "completed", "cancelled", "needs_repair")
    }
    for status, count in result["status_counts"].items():
        cell = view["status_counts"][status]
        assert cell["value_marker"] == value_anchor(cell["ref"], str(count))
    from vestry.application.services.ledger_read_contract import (
        LedgerInstallmentsReadResponse,
    )

    source_payload = {
        key: result[key]
        for key in ("items", "total", "active_only", "query_scope", "status_counts")
    }
    with pytest.raises(ValueError, match="status counts"):
        LedgerInstallmentsReadResponse.model_validate(
            {
                **source_payload,
                "status_counts": {
                    **result["status_counts"],
                    "active": len(expected) + 1,
                },
            }
        )
    for row, original in zip(view["items"], expected, strict=True):
        assert row["category"]["value_marker"] == value_anchor(
            row["category"]["ref"], "Shopping / Devices"
        )
        assert row["tags"][0]["value_marker"] == value_anchor(
            row["tags"][0]["ref"], "Fixed Expenses"
        )
        assert row["account_name"]["value_marker"] == value_anchor(
            row["account_name"]["ref"], "Test Card"
        )
        if original["schedule"]:
            assert row["last_scheduled_date"]["value_marker"] == value_anchor(
                row["last_scheduled_date"]["ref"], original["schedule"][-1]["due_date"]
            )
        else:
            assert "last_scheduled_date" not in row
        assert row["name"]["value_marker"] == value_anchor(
            row["name"]["ref"], original["name"]
        )
        assert row["remaining_schedule_amount"]["value_marker"]
        for projected, source in (
            ("schedule_status", "status"),
            ("progress_basis", "progress_basis"),
        ):
            cell = row[projected]
            assert cell["value_marker"] == value_anchor(cell["ref"], original[source])
        assert "paid_amount" not in row
        assert "installments_paid" not in row
        assert "schedule" not in row
    for index, original in enumerate(expected):
        assert result["items"][index]["paid_amount"] == original["paid_amount"]
        assert (
            result["items"][index]["installments_paid"] == original["installments_paid"]
        )
    assert all(e.source_span_ids for e in attribution.freeze().evidence)
    if expected and expected[0]["schedule"]:
        with pytest.raises(ValueError, match="last scheduled date"):
            LedgerInstallmentsReadResponse.model_validate(
                {
                    **source_payload,
                    "items": [
                        {
                            **source_payload["items"][0],
                            "last_scheduled_date": "2030-01-01",
                        },
                        *source_payload["items"][1:],
                    ],
                }
            )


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
    fee = signatures["fee_per_period"]
    assert fee[3] is None
    assert infer_formula_quantity_signature("x0*x1", (fee, remaining))[:4] == fee[:4]
    rate = signatures["regular_payment_amount"]
    assert rate[3] == "month"
    # A plan count is not a duration. Multiplication cannot silently erase the
    # producer cadence and turn a monthly cash flow into remaining debt.
    assert infer_formula_quantity_signature("x0*x1", (rate, remaining))[:4] == rate[:4]
    with pytest.raises(ValueError):
        infer_formula_quantity_signature(
            "x0*(x1-1)+x2", (rate, remaining, signatures["final_payment_amount"])
        )
    months = ("duration", "month", None, None, None)
    assert infer_formula_quantity_signature(
        "x0*x1+x2", (rate, months, signatures["final_payment_amount"])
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
