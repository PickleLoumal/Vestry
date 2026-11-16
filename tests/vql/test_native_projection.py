"""Native domain values and their evidence survive the model transport."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from tests.vql.test_domain_protocol import inspect_cell, materialize, restored_rows
from vestry.application.services.vql import build_catalog
from vestry.orchestrator.tool_result_store import project_model_output
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.observation_storage import observation_records


def test_result_columns_keep_financial_meaning_without_input_validation_rules():
    from vestry.vql.runtime_contract import result_column

    column = {
        "anyOf": [
            {"type": "number", "minimum": 0},
            {"type": "string", "pattern": "^[0-9]+$"},
        ],
        "title": "Monthly amount",
        "description": "Monthly equivalent, not actual cash flow",
        "currency": "HKD",
        "per_unit": "month",
        "measure": "recurring_rate",
        "nullable": True,
    }
    projected = result_column(column)
    assert projected == {
        "anyOf": [{"type": "number"}, {"type": "string"}],
        "description": column["description"],
        "currency": "HKD",
        "per_unit": "month",
        "measure": "recurring_rate",
        "nullable": True,
    }
    assert column["anyOf"][1]["pattern"] == "^[0-9]+$"


async def project_source(domain, views, payload, parameters=None):
    async def read(_):
        return payload

    catalog = build_catalog(None)
    relations = [replace(catalog.resolve(domain, view), execute=read) for view in views]
    service = DomainQueryEngine(Catalog(relations), session_scope=relational_session)
    # Exercise the public column selection, not a separate test-only projector.
    bundle = await service.execute(
        {
            "queries": [
                {
                    "name": "raw_" + r.view,
                    "domain": domain,
                    "view": r.view,
                    "parameters": parameters or {},
                }
                for r in relations
            ],
            "views": [
                {"name": r.view, "source": "raw_" + r.view, "columns": list(r.columns)}
                for r in relations
            ],
            "outputs": list(views),
        }
    )
    snapshot, model = materialize(bundle)
    return bundle, snapshot, model


@pytest.mark.asyncio
async def test_row_context_is_not_expanded_again_outside_selected_relations():
    payload = {
        "query_scope": {"ledger_id": "ledger", "as_of": "2026-10-15"},
        "accounts": [
            {
                "id": "account",
                "name": "Cash",
                "type": "asset",
                "currency_code": "HKD",
                "current_balance": "100",
                "is_liquid": True,
                "include_net_worth": True,
            }
        ],
    }
    bundle, snapshot, model = await project_source("account", ["default"], payload)
    fields = rows(model, "default")[0]
    assert inspect_cell(fields["name"]) == "Cash"
    assert inspect_cell(fields["type"]) == "asset"
    assert inspect_cell(fields["current_balance"]) == "100.00 HKD"
    assert model["context"] == []
    assert any(o["kind"] == "context" for o in observation_records(bundle))
    assert any(
        e.literal and e.literal.lexical_value == "Cash" for e in snapshot.evidence
    )


def rows(model, name):
    return restored_rows(model, name)


@pytest.mark.asyncio
async def test_row_metadata_and_raw_values_preserve_every_selected_cell():
    from vestry.attribution.references import (
        ModelEvidenceReferenceIndex,
        model_evidence_cell,
    )

    payload = {
        "query_scope": {"ledger_id": "ledger", "as_of": "2026-10-16"},
        "accounts": [
            {
                "id": "cash",
                "name": "Cash",
                "type": "asset",
                "currency_code": "HKD",
                "current_balance": "100",
                "is_liquid": True,
                "include_net_worth": True,
            },
            {
                "id": "card",
                "name": "Card",
                "type": "credit_card",
                "currency_code": "USD",
                "current_balance": "25",
                "is_liquid": False,
                "include_net_worth": False,
            },
        ],
    }
    bundle, snapshot, model = await project_source("account", ["default"], payload)
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    assert model["items"]["default"]["row_evidence"]
    for source, row, raw in zip(
        payload["accounts"],
        rows(model, "default"),
        model["items"]["default"]["rows"],
        strict=True,
    ):
        for field, cell in row.items():
            if "ref" not in cell:
                assert cell == {"state": "unavailable"}
                continue
            expected = model_evidence_cell(
                cell["ref"],
                index.evidence_for_reference(cell["ref"]).model_dump(mode="json"),
            )
            expected["scope"] = payload["query_scope"]
            expected.pop("label", None)
            for key in ("value_marker", "citation_marker", "value"):
                expected.pop(key, None)
            assert {
                key: value for key, value in cell.items() if key != "value"
            } == expected
            if field in source:
                assert raw[field] == source[field]
    assert payload["accounts"][1]["is_liquid"] is False
    assert bundle["sources"]


def test_row_metadata_never_spreads_currency_or_scope_to_other_cells():
    from copy import deepcopy

    from vestry.vql.field_context import factor_context

    row = {
        "a": {"ref": "v1", "value": "1 HKD", "unit": "HKD", "account_id": "a"},
        "b": {"ref": "v2", "value": "2 HKD", "unit": "HKD", "account_id": "a"},
        "c": {"ref": "v3", "value": "3 USD", "unit": "USD", "account_id": "a"},
        "missing": {"state": "unavailable"},
        "null": {"ref": "v4", "value": None, "datatype": "null"},
    }
    original = deepcopy(row)
    columns = {name: {} for name in row}
    metadata = factor_context(columns, [row])
    restored = metadata["cell_evidence"][0]
    assert "unit" not in restored["a"] and restored["c"]["unit"] == "USD"
    for group in metadata["row_evidence"][0]:
        for field in group["columns"]:
            restored[field].update(group["metadata"])
    assert restored == original
    assert row == original


@pytest.mark.asyncio
async def test_health_projects_window_metrics_without_repeating_balance():
    payload = {
        "reporting_currency": "HKD",
        "report": {
            "metrics": {
                "net_worth": {
                    "net_worth": 163850.0,
                    "total_assets": 170000.0,
                    "total_liabilities": 6150.0,
                    "reporting_currency": "HKD",
                    "financial_structure": {
                        "liquid_assets": 163850.0,
                        "liquidity_coverage": {
                            "state": "available",
                            "months": 2.9,
                            "liquid_assets": "163850",
                            "average_monthly_expense": "56500",
                        },
                    },
                },
                "survival_runway": {
                    "months": 81.925,
                    "monthly_net_burn": 2_000.0,
                    "state": "finite",
                },
                "avg_monthly_income": "54500",
                "avg_monthly_expense": "56500",
                "expense_mtd_month": {
                    "current_period": {
                        "start_date": "2026-08-01",
                        "end_date": "2026-08-15",
                    },
                    "prior_period": {
                        "start_date": "2026-07-01",
                        "end_date": "2026-07-15",
                    },
                    "current_mtd_expense": "1234",
                    "prior_mtd_expense": "5678",
                },
            },
            "meta": {
                "query_type": "deep_scan",
                "cash_flow_months": 3,
                "analysis_scope": {
                    "window": {
                        "start_date": "2026-05-01",
                        "end_date": "2026-07-31",
                    }
                },
            },
        },
    }

    bundle, snapshot, model = await project_source(
        "financial", ["health"], payload, {"as_of": "2026-07-31"}
    )
    labels = {e.label for e in snapshot.evidence}
    assert {
        "Zero-Income Emergency Coverage (3-mo)",
        "Net-Burn Runway (3-mo)",
        "Liquid Assets",
    } <= labels
    assert not {"Net Worth", "Total Assets", "Total Liabilities"} & labels
    assert (
        bundle["sources"][0]["data"]["report"]["metrics"]["net_worth"]
        == (payload["report"]["metrics"]["net_worth"])
    )
    health = rows(model, "health")[0]
    assert not any(name.startswith("net_worth.") for name in health)
    assert not any(name.startswith("expense_mtd_month.") for name in health)
    assert "survival_runway.months" not in health
    cell = health["zero_income_coverage_liquid_assets"]
    assert cell["ref"].startswith("v")
    assert (
        "value_marker" not in cell and "value" in cell and "citation_marker" not in cell
    )
    assert inspect_cell(cell) == "163,850.00 HKD"
    assert "report" not in model
    assert "decimal_value" not in json.dumps(model)
    assert len(bundle["sources"]) == 1


@pytest.mark.asyncio
async def test_budget_definition_and_execution_preserve_separate_meanings(monkeypatch):
    import vestry.application.services.vql as application
    from vestry.attribution.scope import scope_fingerprint

    class FakeBudgetRepo:
        def __init__(self, *, market_data_provider) -> None:
            assert market_data_provider is None

        async def get_definition(self, *, month, as_of_date):
            # Both fixture contracts share authored values, never execution
            # metrics. Production repository isolation is tested on PostgreSQL.
            data = await self.get_plan(month=month, as_of_date=as_of_date)
            from vestry.application.services.budget_plan import (
                BudgetPlanDefinitionAvailable,
                BudgetPlanDefinitionCategory,
                BudgetPlanDefinitionTag,
            )

            result = {
                key: value
                for key, value in data.items()
                if key in BudgetPlanDefinitionAvailable.model_fields
            }
            result["categories"] = [
                {
                    key: value
                    for key, value in row.items()
                    if key in BudgetPlanDefinitionCategory.model_fields
                }
                for row in data["categories"]
            ]
            result["tags"] = [
                {
                    key: value
                    for key, value in row.items()
                    if key in BudgetPlanDefinitionTag.model_fields
                }
                for row in data["tags"]
            ]
            return result

        async def get_plan(
            self,
            *,
            month: str,
            as_of_date=None,
            assume_total=None,
        ) -> dict[str, object]:
            assert month == "2026-07"
            assert as_of_date == date(2026, 7, 22)
            assert assume_total is None
            query_scope = {
                "ledger_id": "ledger-test",
                "entity_scope": "ledger:ledger-test",
                "month": month,
                "as_of": "2026-07-22",
                "timezone": "Asia/Hong_Kong",
                "reporting_currency": "HKD",
                "category_grain": "root_expense",
                "respect_budget_exclusion": True,
            }
            return {
                "availability": "available",
                "unavailable_reason": None,
                "issues": [],
                "query_scope": query_scope,
                "scope_fingerprint": scope_fingerprint(query_scope),
                "source_revision": "revision-test",
                "ledger_id": "ledger-test",
                "timezone": "Asia/Hong_Kong",
                "month": month,
                "source_type": "template",
                "effective_month": month,
                "total_amount": Decimal("20000.0"),
                "currency": "HKD",
                "allocated_amount": Decimal("19900.0"),
                "tag_allocated_amount": Decimal("19900.0"),
                "unallocated_amount": Decimal("100.0"),
                "spent": Decimal("19047.62"),
                "remaining": Decimal("952.38"),
                "utilization_pct": 95.24,
                "period_start": "2026-07-01",
                "period_end": "2026-07-31",
                "as_of_date": "2026-07-22",
                "period_month_count": 1,
                "period_day_count": 31,
                "elapsed_day_count": 21,
                "remaining_day_count": 10,
                "period_daily_budget_amount": Decimal("645.16"),
                "daily_budget_amount": Decimal("95.24"),
                "pace": {
                    "status": "deficit",
                    "expected_amount": Decimal("13548.39"),
                    "expected_pct": 67.74,
                    "actual_pct": 95.24,
                    "delta_pct": 27.5,
                    "reserve_amount": Decimal("0.0"),
                    "deficit_amount": Decimal("5499.23"),
                    "expected_basis": "planned",
                    "historical_blend_weight": 0.0,
                    "projected_month_end_amount": Decimal("28121.49"),
                    "projected_remaining_spend": Decimal("9073.87"),
                    "headroom_ratio": 0.1,
                    "eta_date": "2026-07-25",
                    "eta_status": "runs_out_before_month_end",
                    "eta_basis": "current_rate",
                    "projection_method": "current_rate",
                    "historical_risk_pct": None,
                    "historical_risk_band": None,
                    "historical_sample_count": 0,
                    "historical_expected_sample_count": 0,
                    "historical_expected_required_sample_count": 3,
                    "historical_required_sample_count": 5,
                    "historical_effective_sample_count": 0.0,
                    "historical_window_months": 6,
                    "historical_projected_p25_amount": None,
                    "historical_projected_p50_amount": None,
                    "historical_projected_p75_amount": None,
                    "historical_eta_date": None,
                    "historical_unavailable_reason": "insufficient_history",
                },
                "categories": [
                    {
                        "category_id": "cat-shopping",
                        "category_name": "Shopping",
                        "allocated_amount": Decimal("500.0"),
                        "spent": Decimal("1015.12"),
                        "remaining": Decimal("-515.12"),
                        "utilization_pct": 203.02,
                        "allocation_pct": 2.5,
                        "period_daily_budget_amount": Decimal("16.13"),
                        "daily_budget_amount": Decimal("-51.51"),
                        "overspend_amount": Decimal("515.12"),
                        "overspend_pct": Decimal("103.02"),
                    }
                ],
                "leaf_allocations": [
                    {
                        "category_id": "leaf",
                        "parent_category_id": "cat-shopping",
                        "name": "Clothes",
                        "amount": Decimal("250.0"),
                    }
                ],
                "tags": [
                    {
                        "tag": "Unexpected Expenses",
                        "allocated_amount": Decimal("1500.0"),
                        "spent": Decimal("1255.98"),
                        "remaining": Decimal("244.02"),
                        "utilization_pct": 83.73,
                        "allocation_pct": 7.5,
                        "period_daily_budget_amount": Decimal("48.39"),
                        "daily_budget_amount": Decimal("24.4"),
                        "overspend_amount": Decimal("0.0"),
                        "overspend_pct": Decimal("0.0"),
                    }
                ],
            }

    monkeypatch.setattr(application, "LedgerBudgetRepository", FakeBudgetRepo)
    views = [
        "definition",
        "definition_categories",
        "definition_tags",
        "definition_leaves",
        "default",
        "categories",
        "tags",
    ]
    bundle = await DomainQueryEngine(
        build_catalog(None), session_scope=relational_session
    ).execute(
        {
            "queries": [
                {
                    "name": view,
                    "domain": "budget",
                    "view": view,
                    "parameters": {"month": "2026-07", "as_of": "2026-07-22"},
                }
                for view in views
            ],
            "outputs": views,
        }
    )
    _snapshot, model = materialize(bundle)
    assert len(bundle["sources"]) == 2  # One read per producer, not per view.
    definition = next(s["data"] for s in bundle["sources"] if "spent" not in s["data"])
    assert "pace" not in definition
    assert set(definition["categories"][0]) == {
        "category_id",
        "category_name",
        "allocated_amount",
    }
    defined = rows(model, "definition_categories")[0]
    assert inspect_cell(defined["category_name"]) == "Shopping"
    assert "per_unit" not in defined["allocated_amount"]
    assert "spent" not in defined
    assert inspect_cell(rows(model, "categories")[0]["remaining"]) == "-515.12 HKD"
    assert (
        inspect_cell(rows(model, "definition_tags")[0]["tag"]) == "Unexpected Expenses"
    )
    assert inspect_cell(rows(model, "definition_leaves")[0]["name"]) == "Clothes"
    assert inspect_cell(rows(model, "definition_leaves")[0]["amount"]) == "250.00 HKD"
    assert all(cell["ref"].startswith("v") for cell in defined.values())


@pytest.mark.asyncio
async def test_budget_execution_preserves_all_category_and_tag_evidence():
    categories = []
    for index in range(21):
        allocated = 500.0 + (index * 50)
        spent = allocated * (1.25 if index == 0 else (0.95 if index == 1 else 0.4))
        categories.append(
            {
                "category_id": f"cat-{index:02d}",
                "category_name": f"Category {index:02d}",
                "allocated_amount": allocated,
                "spent": spent,
                "remaining": allocated - spent,
                "utilization_pct": spent / allocated * 100,
                "allocation_pct": allocated / 20_000 * 100,
                "period_daily_budget_amount": allocated / 31,
                "daily_budget_amount": (allocated - spent) / 10,
            }
        )
    tags = [
        {
            "tag": name,
            "allocated_amount": 5_000.0,
            "spent": 3_000.0,
            "remaining": 2_000.0,
            "utilization_pct": 60.0,
            "allocation_pct": 25.0,
            "period_daily_budget_amount": 161.29,
            "daily_budget_amount": 200.0,
        }
        for name in ("Fixed Expenses", "Daily Expenses", "Unexpected Expenses")
    ]
    payload = {
        "availability": "available",
        "month": "2026-07",
        "as_of_date": "2026-07-22",
        "currency": "HKD",
        "source_revision": "revision-21",
        "scope_fingerprint": "f" * 64,
        "projection_focus": {
            "category_ids": ["cat-05"],
            "category_names": [],
            "tags": [],
        },
        "total_amount": 20_000.0,
        "allocated_amount": sum(item["allocated_amount"] for item in categories),
        "tag_allocated_amount": 15_000.0,
        "spent": sum(item["spent"] for item in categories),
        "remaining": 7_000.0,
        "utilization_pct": 65.0,
        "period_month_count": 1,
        "period_day_count": 31,
        "elapsed_day_count": 21,
        "remaining_day_count": 10,
        "period_daily_budget_amount": 645.16,
        "daily_budget_amount": 700.0,
        "pace": {
            "status": "deficit",
            "expected_amount": 13_548.39,
            "expected_pct": 67.74,
            "actual_pct": 75.0,
            "delta_pct": 7.26,
            "reserve_amount": 0.0,
            "deficit_amount": 1_451.61,
            "projected_month_end_amount": 22_142.86,
            "projected_remaining_spend": 7_142.86,
            "eta_status": "runs_out_before_month_end",
            "eta_basis": "current_rate",
        },
        "categories": categories,
        "tags": tags,
    }
    bundle, snapshot, model = await project_source(
        "budget",
        ["default", "categories", "tags"],
        payload,
        {"month": "2026-07", "as_of": "2026-07-22"},
    )
    assert len(bundle["sources"]) == 1
    assert len(snapshot.evidence) >= 170
    assert len(rows(model, "categories")) == 21
    assert len(rows(model, "tags")) == 3
    for row in rows(model, "categories"):
        for field in (
            "allocated_amount",
            "spent",
            "remaining",
            "utilization_pct",
            "daily_budget_amount",
        ):
            assert row[field]["ref"].startswith("v")
    assert "decimal_value" not in json.dumps(model)
    assert "source_snapshots" not in model


@pytest.mark.asyncio
async def test_merchant_aggregation_returns_native_cited_rows():
    from vestry.attribution.scope import scope_payload_with_fingerprint

    identity = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "start_date": "2026-04-01",
        "end_date": "2026-06-10",
        "transaction_types": ["expense"],
        "account_ids": [],
        "category_ids": [],
        "currencies": ["HKD"],
    }
    scope = scope_payload_with_fingerprint(
        {
            **identity,
            "cursor_after_currency": None,
            "cursor_after_rank": None,
            "cursor_after_merchant_key": None,
            "limit": 50,
            "query_fingerprint": scope_payload_with_fingerprint(identity)[
                "scope_fingerprint"
            ],
        }
    )
    merchant = {
        "rank": 1,
        "merchant_key": "starbucks central",
        "merchant": "Starbucks Central",
        "currency": "HKD",
        "total_amount": "120.00",
        "transaction_count": 2,
        "average_amount": "60.00",
        "minimum_amount": "60.00",
        "maximum_amount": "60.00",
        "first_transaction_date": "2026-05-10",
        "last_transaction_date": "2026-06-01",
        "is_repeated": True,
    }
    second_merchant = {
        **merchant,
        "rank": 2,
        "merchant_key": "corner tea",
        "merchant": "Corner Tea",
        "total_amount": "18.00",
        "average_amount": "9.00",
        "minimum_amount": "9.00",
        "maximum_amount": "9.00",
    }
    payload = {
        "availability": "available",
        "summary_text": "Merchant spending aggregation completed.",
        "query_scope": scope,
        "scope_fingerprint": scope["scope_fingerprint"],
        "source_revision": "revision-1",
        "matched_transaction_count": 4,
        "merchant_count": 2,
        "returned_merchant_count": 2,
        "next_cursor": "cursor-next",
        "has_more": True,
        "excluded_unidentified_count": 0,
        "currency_totals": [{"currency": "HKD", "amount": "138.00", "count": 4}],
        "merchants": [merchant, second_merchant],
    }
    bundle, _snapshot, model = await project_source(
        "transaction",
        ["merchants"],
        payload,
        {"as_of": "2026-06-10", "start_date": "2026-04-01"},
    )
    merchants = rows(model, "merchants")
    assert len(merchants) == 2
    for row in merchants:
        for field in (
            "merchant",
            "is_repeated",
            "rank",
            "total_amount",
            "transaction_count",
            "first_transaction_date",
            "last_transaction_date",
        ):
            assert row[field]["ref"].startswith("v")
    assert inspect_cell(merchants[1]["merchant"]) == "Corner Tea"
    assert len(bundle["sources"]) == 1


@pytest.mark.asyncio
async def test_account_definition_and_history_share_canonical_projection():
    account = {
        "id": "card-1",
        "name": "Pluse CNY",
        "type": "credit_card",
        "currency_code": "CNY",
        "current_balance": "-1981.30",
    }
    payload = {
        "availability": "available",
        "query_scope": {"ledger_id": "ledger-1", "as_of": "2026-10-14"},
        "count": 1,
        "accounts": [account],
    }
    _bundle, snapshot, model = await project_source("account", ["default"], payload)
    cell = rows(model, "default")[0]["current_balance"]
    evidence = next(
        e for e in snapshot.evidence if e.locator.endswith(".current_balance")
    )
    assert cell["definition"] == evidence.metadata["calculation_method"]
    assert (
        "positive is overpayment, negative is accounting liability"
        in cell["definition"]
    )
    restored = project_model_output(cell, "full")
    assert restored == cell
    assert restored["definition"] == cell["definition"]
    assert project_model_output(restored, "full") == restored
