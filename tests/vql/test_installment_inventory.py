"""Installment inventory uses the canonical plan list, not due occurrences."""

from datetime import date

import pytest
from pydantic_core import to_jsonable_python

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.installments import plan
from tests.support.vql_database import relational_session
from tests.vql.test_domain_protocol import inspect_cell
from vestry.application.services.ledger_reads import LedgerReadService


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments", [{}, {"active_only": False}, {"active_only": True}]
)
@pytest.mark.parametrize("empty", [False, True])
async def test_inventory_scope_and_evidence_survive_native_query(
    arguments, empty, monkeypatch
):
    from tests.vql.test_domain_protocol import materialize
    from tests.vql.test_native_projection import rows as projected_rows
    from vestry.application.services.ledger_read_contract import (
        LedgerInstallmentsReadResponse,
    )
    from vestry.application.services.vql import build_catalog
    from vestry.vql.engine import DomainQueryEngine

    records = (
        []
        if empty
        else [plan(s) for s in ("active", "completed", "cancelled", "needs_repair")]
    )
    calls = []
    category_calls = []

    class Repository:
        async def list(self, *, active_only, selection=None):
            assert selection is None
            calls.append(active_only)
            return [r for r in records if not active_only or r["status"] == "active"]

        async def resolved_ledger_id(self):
            return "current-ledger"

    class Accounts:
        async def get_account_identities(self, account_ids):
            assert account_ids == (["card"] if records else [])
            return [{"id": "card", "name": "Test Card", "card_last4": "1234"}]

    class Categories:
        async def get_identities(self, category_ids):
            category_calls.append(category_ids)
            return {
                key: {"id": key, "name": "设备", "full_path": f"{key} / 设备"}
                for key in category_ids
            }

    service = LedgerReadService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        installment_repo=Repository(),
        account_repo=Accounts(),
        category_repo=Categories(),
        today_provider=lambda: date(2026, 10, 4),
    )
    monkeypatch.setattr(
        "vestry.application.services.vql.LedgerReadService", lambda **_: service
    )
    catalog = build_catalog(None)
    fields = list(catalog.resolve("installment").columns)
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        {
            "queries": [
                {"name": "inventory", "domain": "installment", "parameters": arguments},
                {
                    "name": "schedule",
                    "domain": "installment",
                    "view": "schedule",
                    "parameters": arguments,
                },
                {
                    "name": "tags",
                    "domain": "installment",
                    "view": "tags",
                    "parameters": arguments,
                },
            ],
            "views": [
                {"name": "plans", "source": "inventory", "columns": fields},
                {
                    "name": "monthly_schedule",
                    "source": "schedule",
                    "derive": [
                        {
                            "name": "month",
                            "op": "date_bucket",
                            "field": "due_date",
                            "unit": "month",
                        }
                    ],
                    "group_by": ["currency", "month"],
                    "aggregates": [{"name": "amount", "field": "total", "op": "sum"}],
                    "order_by": [{"field": "month"}],
                },
            ],
            "outputs": ["plans", "schedule", "tags", "monthly_schedule"],
        }
    )
    source = bundle["sources"][0]["data"]
    snapshot, model = materialize(bundle)
    projected = projected_rows(model, "plans")
    from vestry.attribution.compiler import AnswerAttributor

    table = AnswerAttributor.compile_results(
        references=(model["items"]["plans"]["ref"],), evidence=snapshot
    ).document.blocks[0]
    header = table.header[fields.index("paid_amount")]
    assert header.inlines[0].text == "Recorded schedule progress amount"
    active_only = arguments.get("active_only", False)
    expected = [r for r in records if not active_only or r["status"] == "active"]
    from collections import defaultdict
    from decimal import Decimal

    from tests.support.vql_projection import scalar_datasets

    monthly = defaultdict(Decimal)
    for plan_row in expected:
        for payment in plan_row["schedule"]:
            monthly[payment["currency"], payment["due_date"][:7] + "-01"] += Decimal(
                str(payment["total"])
            )
    actual = scalar_datasets(bundle)["monthly_schedule"]["rows"]
    assert {(r["currency"], r["month"]): Decimal(r["amount"]) for r in actual} == dict(
        monthly
    )
    assert category_calls == [[r["category_id"] for r in expected]]
    assert calls == [active_only]
    assert bundle["reads"] == {"executed": 1, "reused": 0}
    assert source["total"] == len(expected) == len(projected)
    assert source["query_scope"]["ledger_id"] == "current-ledger"
    assert source["query_scope"]["active_only"] == active_only
    assert "horizon_date" not in source["query_scope"]
    assert [r["schedule"] for r in source["items"]] == to_jsonable_python(
        [r["schedule"] for r in expected]
    )
    assert source["status_counts"] == {
        status: sum(row["status"] == status for row in expected)
        for status in ("active", "completed", "cancelled", "needs_repair")
    }
    assert len(model["items"]["schedule"]["rows"]) == sum(
        len(r["schedule"]) for r in expected
    )
    with pytest.raises(ValueError, match="status counts"):
        LedgerInstallmentsReadResponse.model_validate(
            {
                **source,
                "status_counts": {
                    **source["status_counts"],
                    "active": len(expected) + 1,
                },
            }
        )
    for row, original in zip(projected, expected, strict=True):
        for field, value in (
            ("name", original["name"]),
            ("status", original["status"]),
            ("progress_basis", original["progress_basis"]),
            ("account_name", "Test Card"),
            ("category_id", original["category_id"]),
            ("category_name", "设备"),
            ("category_path", f"{original['category_id']} / 设备"),
        ):
            assert inspect_cell(row[field]) == value
            assert row[field]["ref"].startswith("v")
        if original["schedule"]:
            assert (
                inspect_cell(row["last_scheduled_date"])
                == original["schedule"][-1]["due_date"]
            )
        else:
            assert inspect_cell(row["last_scheduled_date"]) is None
            assert row["last_scheduled_date"]["datatype"] == "null"
        assert row["paid_amount"]["measure"] == "installment_recorded_progress_amount"
        assert (
            row["installments_paid"]["measure"]
            == "installment_recorded_progress_periods"
        )
    tags = projected_rows(model, "tags")
    assert [
        (inspect_cell(r["installment_id"]), inspect_cell(r["tag"])) for r in tags
    ] == [(row["id"], tag) for row in expected for tag in row["tags"]]
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot

    monthly_answer = AnswerAttributor.compile_results(
        references=(model["items"]["monthly_schedule"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    replay = verify_answer_snapshot(
        monthly_answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert replay.status == ("not_applicable" if empty else "passed"), [
        (e.evidence_id, e.reason_codes) for e in replay.evidence if e.status != "passed"
    ]
    for schedule_row in projected_rows(model, "schedule"):
        for field in ("sequence", "principal", "fee"):
            assert schedule_row[field]["ref"]
    assert all(e.source_span_ids for e in snapshot.evidence)
    if expected and expected[0]["schedule"]:
        with pytest.raises(ValueError, match="last scheduled date"):
            LedgerInstallmentsReadResponse.model_validate(
                {
                    **source,
                    "items": [
                        {**source["items"][0], "last_scheduled_date": "2030-01-01"},
                        *source["items"][1:],
                    ],
                }
            )


def test_installment_amounts_combine_with_counts_and_final_payment():
    from vestry.application.services.ledger_evidence import (
        extract_installments_read_evidence,
    )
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
    from vestry.application.services.ledger_evidence import (
        extract_upcoming_payments_read_evidence,
    )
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
