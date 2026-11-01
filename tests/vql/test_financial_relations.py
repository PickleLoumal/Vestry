"""Financial semantics through native VQL relations and their evidence."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from tests.support.vql_database import relational_session
from vestry.application.services.financial_analysis_contract import QuantBalance
from vestry.application.services.vql_financial import financial_relations
from vestry.data_contract import columns_for_model
from vestry.ledger.cashflow_windows import resolve_period_bounds
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.results import result_observations


async def test_health_series_preserves_fields_before_population_aggregation():
    from tests.support.vql_projection import scalar_datasets
    from tests.vql.test_domain_protocol import materialize
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot

    series = [
        {
            "period": f"2026-{month:02}",
            "income": "200" if month > 1 else "0",
            "expense": "100" if month > 1 else "0",
            "net": "100" if month > 1 else "0",
            "is_partial": False,
            "transaction_count": 3 if month > 1 else 0,
        }
        for month in range(1, 5)
    ]

    async def read(_parameters):
        scope = {
            "ledger_id": "ledger-test",
            "as_of": "2026-05-01",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-01-01", "end_date": "2026-04-30"},
        }
        return {
            "report": {
                "metrics": {"cash_flow": series},
                "meta": {
                    "query_type": "deep_scan",
                    "cash_flow_months": 4,
                    "analysis_scope": scope,
                },
            },
            "reporting_currency": "HKD",
            "query_scope": scope,
        }

    relation = Catalog(financial_relations(None, columns_for_model)).resolve(
        "financial", "health_cashflow"
    )
    program = {
        "queries": [
            {
                "name": "months",
                "domain": "financial",
                "view": "health_cashflow",
                "parameters": {
                    "as_of": "2026-05-01",
                    "start_date": "2026-01-01",
                    "end_date": "2026-04-30",
                },
            }
        ],
        "views": [
            {
                "name": "active",
                "source": "months",
                "where": [{"field": "transaction_count", "op": "gt", "value": 0}],
                "aggregates": [
                    {"name": "months", "op": "count"},
                    {"name": "income", "op": "mean", "field": "income"},
                    {"name": "expense", "op": "mean", "field": "expense"},
                ],
            }
        ],
        "outputs": ["months", "active"],
    }
    bundle = await DomainQueryEngine(
        Catalog([replace(relation, execute=read)]), session_scope=relational_session
    ).execute(program)
    datasets = scalar_datasets(bundle)
    for actual, expected in zip(datasets["months"]["rows"], series, strict=True):
        assert actual.keys() == expected.keys() | {
            "currency",
            "window_start_date",
            "window_end_date",
            "month_count",
        }
        assert actual["currency"] == "HKD"
        assert actual["window_start_date"] == "2026-01-01"
        assert actual["window_end_date"] == "2026-04-30"
        assert Decimal(actual["month_count"]) == 4
        for field, value in expected.items():
            if type(value) is int:
                assert Decimal(actual[field]) == value
            else:
                assert actual[field] == value
    assert [
        {name: Decimal(value) for name, value in row.items()}
        for row in datasets["active"]["rows"]
    ] == [{"months": Decimal(3), "income": Decimal(200), "expense": Decimal(100)}]
    count_paths = {
        row["cells"]["month_count"] for row in bundle["items"]["months"]["rows"]
    }
    assert count_paths == {"sources.0.data.report.meta.cash_flow_months"}
    count = next(
        observation
        for observation in result_observations(bundle)
        if observation.locator in count_paths
    )
    assert count.numeric_value == 4
    assert count.unit == "month"
    assert bundle["reads"] == {"executed": 1, "reused": 0}
    assert (
        sum(source["producer"] == "financial.health" for source in bundle["sources"])
        == 1
    )
    evidence, model = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=tuple(item["ref"] for item in model["items"].values()),
        evidence=evidence,
    )
    source = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=program,
        payload=bundle,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(source,)
    )
    assert verification.status == "passed", verification


async def _query_bundle(repo, view, arguments, domain="financial"):
    with patch(
        "vestry.application.services.vql_financial.QuantAgent",
        return_value=SimpleNamespace(sql_repo=repo, market_data_provider=None),
    ):
        relations = financial_relations(None, columns_for_model)
    selected = Catalog(relations).resolve(domain, view)
    parameters = dict(arguments)
    if "as_of" in selected.parameters.model_fields:
        parameters.setdefault("as_of", "2026-08-31")
    # Request every view of this producer once, including its summary evidence.
    bundle = await DomainQueryEngine(
        Catalog(relations), session_scope=relational_session
    ).execute(
        {
            "queries": [
                {
                    "name": r.view,
                    "domain": r.domain,
                    "view": r.view,
                    "parameters": parameters,
                }
                for r in relations
                if r.producer == selected.producer
                and r.parameters == selected.parameters
            ]
        }
    )
    return bundle


async def _query(repo, view, arguments, domain="financial"):
    bundle = await _query_bundle(repo, view, arguments, domain)
    attached = materialize_tool_evidence(
        "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
    ).payload
    assert len(bundle["sources"]) == 1
    data = bundle["sources"][0]["data"]
    # Source-relative coordinates make the domain assertions independent of
    # the containing source index. The runtime has already checked full paths.
    return {
        **data,
        "evidence": [
            {**e, "locator": e["locator"].removeprefix("sources.0.data.")}
            for e in attached["evidence"]
        ],
    }


def test_balance_shape_rejects_arbitrary_nested_payload():
    with pytest.raises(ValidationError):
        QuantBalance.model_validate({"totally_wrong_nested_shape": {"amount": "bad"}})
    schema = QuantBalance.model_json_schema()
    assert schema["additionalProperties"] is False
    assert not {"tool_name", "evidence", "query_scope"} & schema["properties"].keys()


def test_balance_rejects_negative_installment_commitments():
    with pytest.raises(ValidationError):
        QuantBalance.model_validate(
            {
                "total_assets": 10000,
                "total_liabilities": 1000,
                "net_worth": 9000,
                "liquid_assets": 5000,
                "currency": "HKD",
                "financial_structure": {
                    "liquid_assets": 5000,
                    "installment_commitments": -1,
                },
            }
        )


class _StubSqlRepo:
    resolve_cashflow_window = LedgerAnalyticsRepository.resolve_cashflow_window

    def __init__(self, ledger_id: str = "ledger-quant-test") -> None:
        self.cashflow_calls: list[int] = []
        self.ledger_id = ledger_id

    async def resolved_ledger_id(self) -> str:
        return self.ledger_id

    async def get_reporting_currency(self) -> str:
        return "USD"

    async def get_monthly_cashflow(self, *, scope):
        self.cashflow_calls.append(scope.window.months)
        return [
            {
                "period": "2026-01",
                "income": 10_000.0,
                "expense": 6_000.0,
                "net": 4_000.0,
                "is_partial": False,
                "transaction_count": 2,
            },
            {
                "period": "2026-02",
                "income": 10_000.0,
                "expense": 6_800.0,
                "net": 3_200.0,
                "is_partial": False,
                "transaction_count": 2,
            },
        ]

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: date | None = None,
    ):
        _ = as_of
        coverage = (
            {
                "state": "available",
                "months": round(200_000.0 / avg_monthly_expense, 2),
            }
            if avg_monthly_expense is not None and avg_monthly_expense > 0
            else {"state": "unavailable", "months": None}
        )
        return {
            "net_worth": 500_000.0,
            "total_assets": 600_000.0,
            "total_liabilities": 100_000.0,
            "reporting_currency": "USD",
            "financial_structure": {
                "liquid_assets": 200_000.0,
                "liquidity_coverage": coverage,
            },
        }


class _InstallmentBalanceRepo(_StubSqlRepo):
    async def get_reporting_currency(self) -> str:
        return "HKD"

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: date | None = None,
    ):
        _ = (avg_monthly_expense, as_of)
        return {
            "net_worth": 95_000.0,
            "total_assets": 120_000.0,
            "total_liabilities": 25_000.0,
            "reporting_currency": "HKD",
            "assets_breakdown": [],
            "financial_structure": {
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": 40_000.0,
                    "average_monthly_expense": None,
                    "reason": "missing_expense_baseline",
                },
                "mortgage_debt": 0.0,
                "other_debt": 25_000.0,
                "installment_commitments": 8_000.0,
                "liquid_assets": 40_000.0,
            },
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("covered", [True, False])
async def test_balance_position_coverage_survives_vql_materialization(
    covered: bool,
) -> None:
    coverage = {
        "availability": "available" if covered else "unavailable",
        "reason": None if covered else "installment_history_incomplete",
        "as_of": "2026-10-13",
        "covered_from": date(2026, 1, 1),
        "missing_account_ids": [],
        "missing_installment_ids": [] if covered else ["plan-with-missing-history"],
    }

    class Repo(_InstallmentBalanceRepo):
        async def get_net_worth(self, *args, **kwargs):
            result = await super().get_net_worth(*args, **kwargs)
            result["coverage"] = coverage
            if not covered:
                for field in ("total_assets", "total_liabilities", "net_worth"):
                    result[field] = None
            return result

    result = await _query(Repo(), "balance", {"as_of": "2026-10-13"})
    materialized = result
    assert materialized["balance"]["coverage"] == {
        **coverage,
        "covered_from": "2026-01-01",
    }
    assert (materialized["balance"]["net_worth"] is not None) == covered


@pytest.mark.asyncio
async def test_balance_default_includes_aggregate_financial_structure() -> None:
    result = await _query(_InstallmentBalanceRepo(), "balance", {})

    assert (
        result["balance"]["financial_structure"]["installment_commitments"] == 8_000.0
    )
    commitment = next(
        item
        for item in result["evidence"]
        if item["label"] == "Outstanding installments (all due dates)"
    )
    assert commitment["quantity"]["decimal_value"] == "8000.0"
    assert commitment["quantity"]["currency"] == "HKD"


@pytest.mark.asyncio
async def test_balance_as_of_is_executed_and_scoped_at_the_same_date() -> None:
    class _HistoricalBalanceRepo(_InstallmentBalanceRepo):
        received_as_of: date | None = None

        async def get_net_worth(
            self,
            avg_monthly_expense: float | None = None,
            *,
            as_of: date | None = None,
        ):
            self.received_as_of = as_of
            return await super().get_net_worth(
                avg_monthly_expense,
                as_of=as_of,
            )

    repo = _HistoricalBalanceRepo()
    result = await _query(repo, "balance", {"as_of": "2026-07-31"})

    assert repo.received_as_of == date(2026, 7, 31)
    assert result["query_scope"]["as_of"] == "2026-07-31"
    assert result["query_scope"]["parameters"]["as_of"] == "2026-07-31"

    from vestry.application.services.vql import build_catalog

    for view in ("balance", "cashflow"):
        schema = build_catalog(None).resolve("financial", view).parameter_schema()
        assert "as_of" not in schema.get("required", [])


@pytest.mark.asyncio
async def test_expense_compares_categories_across_equal_periods() -> None:
    from vestry.application.services.financial_analysis import expenses

    class _ExpenseRepo:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def get_expenses_by_period(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("start_date") == "2026-01-01":
                return {
                    "currency": "HKD",
                    "total_expense": 120.0,
                    "source_transaction_count": 2,
                    "matched_transaction_count": 2,
                    "categories": [
                        {
                            "category_id": "dining",
                            "name": "餐饮",
                            "path": "餐饮",
                            "amount": 100.0,
                            "percentage": 83.33,
                        },
                        {
                            "category_id": "social",
                            "name": "社交",
                            "path": "社交",
                            "amount": 20.0,
                            "percentage": 16.67,
                        },
                    ],
                }
            return {
                "currency": "HKD",
                "period": "2026-03-01_to_2026-04-30",
                "start_date": "2026-03-01",
                "end_date": "2026-04-30",
                "total_expense": 230.0,
                "source_transaction_count": 2,
                "matched_transaction_count": 2,
                "categories": [
                    {
                        "category_id": "dining",
                        "name": "餐饮",
                        "path": "餐饮",
                        "amount": 150.0,
                        "percentage": 65.22,
                    },
                    {
                        "category_id": "social",
                        "name": "社交",
                        "path": "社交",
                        "amount": 80.0,
                        "percentage": 34.78,
                    },
                ],
                "comparison": {
                    "compare_to": "prev_period",
                    "current_start_date": "2026-03-01",
                    "current_end_date": "2026-04-30",
                    "previous_start_date": "2026-01-01",
                    "previous_end_date": "2026-02-28",
                    "prev_total": 120.0,
                    "change_amount": 110.0,
                    "change_pct": 91.67,
                    "percentage_state": "available",
                    "percentage_unavailable_reason": None,
                },
            }

    repo = _ExpenseRepo()
    out = await expenses(
        SimpleNamespace(sql_repo=repo),
        as_of="2026-04-30",
        period="last_2_complete_months",
        compare_to="prev_period",
        top_n=1,
    )

    assert len(repo.calls) == 2
    assert repo.calls[0]["as_of"] == date(2026, 4, 30)
    assert repo.calls[0]["top_n"] == 0
    assert repo.calls[1]["top_n"] == 0
    assert [item["category_id"] for item in out["expense_breakdown"]["categories"]] == [
        "social"
    ]
    comparison = out["expense_breakdown"]["comparison"]["categories"]
    assert [item["category_id"] for item in comparison] == ["social"]
    assert comparison[0]["change_amount"] == 60.0
    assert comparison[0]["change_pct"] == 300.0


@pytest.mark.asyncio
async def test_expense_compares_calendar_month_to_aligned_trailing_average() -> None:
    from vestry.application.services.financial_analysis import expenses

    class _ExpenseRepo:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def get_expenses_by_period(self, **kwargs):
            self.calls.append(kwargs)
            window = (kwargs.get("start_date"), kwargs.get("end_date"))
            rows_by_window = {
                (None, None): ("2026-09-01", "2026-09-10", 450, 300, 150),
                ("2026-08-01", "2026-08-10"): (
                    "2026-08-01",
                    "2026-08-10",
                    300,
                    200,
                    100,
                ),
                ("2026-07-01", "2026-07-10"): (
                    "2026-07-01",
                    "2026-07-10",
                    210,
                    100,
                    110,
                ),
                ("2026-06-01", "2026-06-10"): (
                    "2026-06-01",
                    "2026-06-10",
                    210,
                    90,
                    120,
                ),
            }
            start, end, total, dining, social = rows_by_window[window]
            return {
                "currency": "HKD",
                "period": "this_month" if window == (None, None) else "custom",
                "start_date": start,
                "end_date": end,
                "total_expense": total,
                "source_transaction_count": 2,
                "matched_transaction_count": 2,
                "categories": [
                    {
                        "category_id": "dining",
                        "name": "Dining",
                        "path": "Dining",
                        "amount": dining,
                        "percentage": round(dining / total * 100, 2),
                    },
                    {
                        "category_id": "social",
                        "name": "Social",
                        "path": "Social",
                        "amount": social,
                        "percentage": round(social / total * 100, 2),
                    },
                ],
            }

    repo = _ExpenseRepo()
    out = await expenses(
        SimpleNamespace(sql_repo=repo),
        as_of="2026-09-10",
        period="this_month",
        compare_to="calendar_month",
        comparison_months=3,
        top_n=1,
    )

    assert [(call["start_date"], call["end_date"]) for call in repo.calls] == [
        (None, None),
        ("2026-08-01", "2026-08-10"),
        ("2026-07-01", "2026-07-10"),
        ("2026-06-01", "2026-06-10"),
    ]
    assert all(call["as_of"] == date(2026, 9, 10) for call in repo.calls)
    comparison = out["expense_breakdown"]["comparison"]
    assert comparison["alignment"] == "calendar_month_to_date"
    assert comparison["trailing_months"] == 3
    assert comparison["trailing_average"] == 240.0
    assert comparison["change_from_trailing_average"] == 210.0
    assert comparison["change_from_trailing_average_pct"] == 87.5
    assert comparison["current_period_state"] == "partial"
    assert [row["category_id"] for row in comparison["categories"]] == ["dining"]
    dining = comparison["categories"][0]
    assert dining["current_amount"] == 300.0
    assert dining["previous_amount"] == 200.0
    assert dining["change_amount"] == 100.0
    assert dining["change_pct"] == 50.0
    assert dining["trailing_average"] == 130.0
    assert dining["change_from_trailing_average"] == 170.0
    assert dining["change_from_trailing_average_pct"] == Decimal(170) / 130 * 100
    assert [row["amount"] for row in dining["trailing_periods"]] == [
        200.0,
        100.0,
        90.0,
    ]


@pytest.mark.asyncio
async def test_financial_read_context_preserves_observation_date() -> None:
    from vestry.application.services.financial_context import (
        resolve_repository_financial_context,
    )

    context = await resolve_repository_financial_context(
        _StubSqlRepo(), as_of="2026-08-14", require_as_of=True
    )
    assert context.as_of == "2026-08-14"
    assert context.reporting_currency == "USD"
    assert context.ledger_id == "ledger-quant-test"


@pytest.mark.asyncio
async def test_cashflow_publishes_monthly_and_window_net_evidence() -> None:
    out = await _query(_StubSqlRepo(), "cashflow", {"period": "last_2_months"})

    assert out["cash_flow_summary"] == {
        "income_total": "20000.0",
        "expense_total": "12800.0",
        "net_total": "7200.0",
        "month_count": 2,
        "monthly_average": {"income": "10000.0", "expense": "6400.0", "net": "3600.0"},
    }
    evidence_by_label = {item["label"]: item for item in out["evidence"]}
    average = evidence_by_label["Average Monthly Expense"]
    assert average["quantity"]["per_unit"] == "month"
    assert average["quantity"]["decimal_value"] == "6400.0"
    assert average["derivation"]["expression"] == "x0 / x1"
    assert (
        evidence_by_label["Monthly Net Cash Flow: 2026-01"]["display_value"]
        == "4,000.00 USD"
    )
    assert evidence_by_label["Cash Flow Window Net"]["display_value"] == (
        "7,200.00 USD"
    )


@pytest.mark.asyncio
async def test_cashflow_summary_exposes_its_window_as_native_result_coordinates():
    from tests.support.vql_projection import scalar_datasets

    bundle = await _query_bundle(
        _StubSqlRepo(), "cashflow", {"period": "last_2_months"}
    )
    summary = scalar_datasets(bundle)["cashflow_summary"]
    row = summary["rows"][0]
    assert row["window_start_date"] == "2026-07-01"
    assert row["window_end_date"] == "2026-08-31"
    item = bundle["items"]["cashflow_summary"]
    assert item["default_columns"][:2] == ["window_start_date", "window_end_date"]
    for name in ("window_start_date", "window_end_date"):
        observation = next(
            x
            for x in result_observations(bundle)
            if x.locator == item["rows"][0]["cells"][name]
        )
        assert observation.literal.lexical_value == row[name]


@pytest.mark.asyncio
async def test_recorded_cashflow_does_not_read_unrequested_onboarding_estimates():
    class Repo(_StubSqlRepo):
        def monthly_estimate_relation(self, *, as_of: date):
            raise AssertionError(f"Estimate at {as_of} is a separate requested source")

        async def get_monthly_cashflow(self, **kwargs):
            del kwargs
            return []

    output = await _query(Repo(), "cashflow", {"as_of": "2026-10-04"})
    result = output
    assert result["cash_flow_summary"] is None
    assert "monthly_estimate" not in result
    assert not any("(onboarding)" in item["label"] for item in result["evidence"])


@pytest.mark.asyncio
async def test_cashflow_filter_scope_reaches_native_values_and_evidence():
    result = await _query(_StubSqlRepo(), "cashflow", {"period": "last_2_months"})
    assert result["query_scope"]["respect_ei_exclusion"] is True
    assert result["query_scope"]["window"] == result["cash_flow_window"]
    quantities = [item for item in result["evidence"] if item.get("quantity")]
    assert quantities
    for item in quantities:
        assert item["metadata"]["scope_payload"]["respect_ei_exclusion"] is True


@pytest.mark.asyncio
async def test_cashflow_as_of_is_executed_and_scoped_at_the_same_date() -> None:
    class _HistoricalCashflowRepo(_StubSqlRepo):
        received_window = None

        async def get_monthly_cashflow(self, *, scope):
            self.received_window = scope.window
            return await super().get_monthly_cashflow(scope=scope)

    repo = _HistoricalCashflowRepo()
    result = await _query(
        repo, "cashflow", {"period": "last_2_months", "as_of": "2026-07-31"}
    )

    assert repo.received_window.as_of == date(2026, 7, 31)
    assert result["cash_flow_window"]["as_of"] == "2026-07-31"
    assert result["query_scope"]["as_of"] == "2026-07-31"
    assert result["query_scope"]["parameters"]["as_of"] == "2026-07-31"

    from vestry.application.services.vql import build_catalog

    for view in ("balance", "cashflow"):
        schema = build_catalog(None).resolve("financial", view).parameter_schema()
        assert "as_of" not in schema.get("required", [])


@pytest.mark.asyncio
async def test_cashflow_explicit_dates_preserve_clipped_months_and_source_scope() -> (
    None
):
    class Repo(_StubSqlRepo):
        async def get_monthly_cashflow(self, *, scope):
            window = scope.window
            self.window = window
            return [
                {
                    "period": period,
                    "income": "100",
                    "expense": "40",
                    "net": "60",
                    "is_partial": window.is_partial(period),
                    "transaction_count": 2,
                }
                for period in window.periods
            ]

    repo = Repo()
    output = await _query(
        repo,
        "cashflow",
        {"as_of": "2026-09-30", "start_date": "2026-07-15", "end_date": "2026-09-12"},
    )
    assert repo.window.start_date == date(2026, 7, 15)
    assert repo.window.end_date == date(2026, 9, 12)
    assert output["cash_flow_window"]["partial_periods"] == ["2026-09", "2026-07"]
    assert output["query_scope"]["start_date"] == "2026-07-15"
    assert output["query_scope"]["end_date"] == "2026-09-12"
    assert output["cash_flow_summary"]["net_total"] == "180"


@pytest.mark.parametrize(
    "start,end",
    [
        (None, date(2026, 9, 30)),
        (date(2026, 9, 1), None),
        (date(2026, 9, 30), date(2026, 9, 1)),
        (date(2026, 9, 1), date(2026, 10, 1)),
    ],
)
def test_cashflow_rejects_incomplete_or_out_of_cutoff_dates(start, end) -> None:
    from vestry.ledger.cashflow_windows import CashFlowWindow

    with pytest.raises(ValueError):
        CashFlowWindow.resolve(
            mode="trailing_months",
            months=3,
            as_of=date(2026, 9, 30),
            start_date=start,
            end_date=end,
        )


@pytest.mark.asyncio
async def test_empty_cashflow_emits_availability_without_zero_facts() -> None:
    class _EmptyRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, *, scope):
            del scope
            return []

        async def get_reporting_currency(self) -> str:
            return "HKD"

    out = await _query(_EmptyRepo(), "cashflow", {"period": "last_3_months"})

    assert out["health"]["status"] == "empty"
    assert out["availability"] == "empty"
    availability = [e for e in out["evidence"] if e["metadata"].get("health_status")]
    assert len(availability) == 1
    assert availability[0]["display_value"] == "Empty"
    assert availability[0]["quantity"] is None
    assert not any(
        e["quantity"] and e["quantity"]["dimension"] == "currency"
        for e in out["evidence"]
    )


@pytest.mark.asyncio
async def test_zero_filled_cashflow_is_available_recorded_activity() -> None:
    class _ZeroFilledRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, *, scope):
            periods = scope.window.periods
            return [
                {
                    "period": period,
                    "income": 0.0,
                    "expense": 0.0,
                    "net": 0.0,
                    "is_partial": False,
                    "transaction_count": 0,
                }
                for period in periods
            ]

        async def get_reporting_currency(self) -> str:
            return "HKD"

    result = await _query(_ZeroFilledRepo(), "cashflow", {"period": "last_3_months"})

    assert result["availability"] == "available"
    assert result["health"]["status"] == "healthy"
    assert result["health"]["user_action_required"] is None
    quantities = [item for item in result["evidence"] if item["quantity"] is not None]
    amounts = [
        item for item in quantities if item["quantity"]["dimension"] == "currency"
    ]
    assert len(amounts) == 15  # Three months, window totals and monthly averages.
    assert all(Decimal(item["quantity"]["decimal_value"]) == 0 for item in amounts)
    months = next(
        item
        for item in quantities
        if item["locator"] == "cash_flow_summary.month_count"
    )
    assert months["quantity"]["decimal_value"] == "3"
    assert months["quantity"]["canonical_unit"] == "month"
    assert all("Runway" not in item["label"] for item in result["evidence"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("view", "total_key", "list_key"),
    [
        ("expenses", "total_expense", "categories"),
        ("income", "total_income", "sources"),
    ],
)
async def test_empty_flow_breakdown_preserves_available_recorded_zero(
    view: str,
    total_key: str,
    list_key: str,
) -> None:
    class _EmptyFlowRepo(_StubSqlRepo):
        async def get_reporting_currency(self) -> str:
            return "HKD"

        @staticmethod
        def _result() -> dict[str, object]:
            return {
                "period": "2026-07-01 to 2026-07-31",
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                total_key: 0.0,
                list_key: [],
                "currency": "HKD",
                "source_transaction_count": 0,
                "matched_transaction_count": 0,
                "filters": {
                    "transaction_type": "expense" if view == "expenses" else "income",
                    "categories": None,
                    "exclude_categories": None,
                    "min_amount": None,
                    "max_amount": None,
                    "group_by": "category",
                    "sort_by": "amount",
                    "category_match": "exact",
                    "category_view": "full_path",
                    "respect_ei_exclusion": True,
                },
            }

        async def get_expenses_by_period(self, **_arguments):
            return self._result()

        async def get_income_by_period(self, **_arguments):
            return self._result()

    result = await _query(_EmptyFlowRepo(), view, {"as_of": "2026-07-31"})

    assert result["availability"] == "available"
    assert result["health"]["status"] == "healthy"
    assert result["health"]["user_action_required"] is None
    totals = [
        item
        for item in result["evidence"]
        if item["quantity"] and item["quantity"]["dimension"] == "currency"
    ]
    assert len(totals) == 1
    breakdown = "expense_breakdown" if view == "expenses" else "income_breakdown"
    assert totals[0]["locator"] == f"{breakdown}.{total_key}"
    assert totals[0]["quantity"]["decimal_value"] == "0.0"
    assert totals[0]["display_value"] == "0.00 HKD"

    # An unavailable source must not turn a placeholder zero into evidence.
    from vestry.agents.quant.evidence import extract_quant_evidence

    unavailable = {**result, "health": {"status": "unavailable"}}
    assert extract_quant_evidence(unavailable) == []


@pytest.mark.asyncio
async def test_balance_scope_uses_the_balance_currency():
    class Repo(_InstallmentBalanceRepo):
        async def get_reporting_currency(self):
            return "USD"

    result = await _query(Repo(), "balance", {"as_of": "2026-07-31"})
    assert (
        result["query_scope"]["reporting_currency"]
        == result["balance"]["currency"]
        == "HKD"
    )


@pytest.mark.asyncio
async def test_empty_data_context_is_projected_and_independently_replayable():
    from tests.vql.test_domain_protocol import materialize
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot

    class Repo(_StubSqlRepo):
        async def get_monthly_cashflow(self, **_kwargs):
            return []

    bundle = await _query_bundle(Repo(), "cashflow", {"as_of": "2026-08-31"})
    snapshot, model = materialize(bundle)
    assert len(model["context"]) == 1
    assert model["context"][0]["value"] == "Empty"
    source = next(e for e in snapshot.evidence if e.locator.endswith("health.status"))
    handle = next(h for h in snapshot.handles if h.evidence_id == source.evidence_id)
    answer = AnswerAttributor.compile(
        raw_markdown=f"No recorded activity. [cite:{handle.alias}]",
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=bundle["plan"],
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    audit = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert audit.status == "passed", audit.model_dump(mode="json")


@pytest.mark.asyncio
async def test_position_membership_survives_native_and_history_projection():
    from tests.support.vql_projection import runtime_datasets
    from tests.vql.test_domain_protocol import materialize
    from vestry.attribution.references import model_evidence_cell

    class Repo(_InstallmentBalanceRepo):
        async def get_net_worth(self, *args, **kwargs):
            result = await super().get_net_worth(*args, **kwargs)
            result["positions"] = [
                {
                    "position_id": f"account:{identity}",
                    "position_kind": (
                        "credit_balance_asset"
                        if kind == "credit_card"
                        else "overdraft_liability"
                        if value < 0
                        else "asset_balance"
                    ),
                    "account_id": identity,
                    "installment_id": None,
                    "name": name,
                    "account_type": kind,
                    "source_currency": "HKD",
                    "source_contribution": value,
                    "currency": "HKD",
                    "asset_amount": max(value, 0),
                    "liability_amount": max(-value, 0),
                    "net_worth_contribution": value,
                    "is_liquid": liquidity,
                    "debt_class": None,
                    "included_in_liquid_assets": kind == "asset" and value > 0,
                }
                for identity, name, kind, value, liquidity in (
                    ("card", "Card credit", "credit_card", 300, False),
                    ("asset", "Mastercard named asset", "asset", 5000, True),
                    ("overdraft", "Negative asset", "asset", -200, "unclassified"),
                )
            ]
            return result

    bundle = await _query_bundle(Repo(), "positions", {"as_of": "2026-08-31"})
    # Exercise the default-column selection used by generated analysis code,
    # not just the full table or separate evidence metadata.
    dataset = runtime_datasets(bundle)["positions"]
    defaults = {
        row["name"]["value"]: {
            field: row[field]["value"] for field in dataset["default_columns"]
        }
        for row in dataset["rows"]
    }
    assert defaults["Card credit"]["included_in_liquid_assets"] is False
    assert defaults["Card credit"]["is_liquid"] is False
    assert defaults["Mastercard named asset"]["included_in_liquid_assets"] is True
    assert "included_in_cash_assets" not in defaults["Mastercard named asset"]
    assert defaults["Mastercard named asset"]["is_liquid"] is True
    assert defaults["Negative asset"]["included_in_liquid_assets"] is False
    bundle["plan"]["outputs"] = ["positions"]
    snapshot, model = materialize(bundle)
    from tests.vql.test_domain_protocol import restored_rows

    values = [
        row["net_worth_contribution"] for row in restored_rows(model, "positions")
    ]
    by_account = {value["account_id"]: value for value in values}
    assert by_account["card"]["account_type"] == "credit_card"
    assert by_account["card"]["included_in_liquid_assets"] is False
    assert "included_in_cash_assets" not in by_account["card"]
    assert by_account["asset"]["account_type"] == "asset"
    assert by_account["asset"]["included_in_liquid_assets"] is True
    assert "included_in_cash_assets" not in by_account["asset"]
    assert by_account["overdraft"]["account_type"] == "asset"
    assert by_account["overdraft"]["included_in_liquid_assets"] is False
    assert by_account["overdraft"]["position_kind"] == "overdraft_liability"
    assert "-200" in by_account["overdraft"]["value"]
    # A retained evidence record uses the same cell projection as the live VQL
    # table, including membership that is common to a column or varies by row.
    for value in by_account.values():
        evidence = next(
            e
            for e in snapshot.evidence
            if e.metadata.get("account_id") == value["account_id"]
            and e.metadata.get("metric_type") == "net_worth_contribution"
        )
        restored = model_evidence_cell(value["ref"], evidence.model_dump(mode="json"))
        for field in (
            "account_type",
            "is_liquid",
            "included_in_liquid_assets",
        ):
            if field in restored:
                assert restored[field] == value[field]


def test_account_classification_has_one_semantic_contract_across_relations():
    from pydantic import TypeAdapter

    from vestry.application.services.vql import build_catalog
    from vestry.ledger.account_classification import AccountType

    catalog = build_catalog(None)
    expected = TypeAdapter(AccountType).json_schema()
    for domain, view, field in (
        ("account", "default", "type"),
        ("financial", "positions", "account_type"),
        ("payment", "default", "account_type"),
    ):
        column = catalog.resolve(domain, view).columns[field]
        assert column["enum"] == expected["enum"], (domain, view)
        assert column["description"] == expected["description"], (domain, view)


@pytest.mark.asyncio
@pytest.mark.parametrize("view", ["income_trend", "expense_trend"])
async def test_series_defaults_to_months_and_uses_the_whole_requested_window(view):
    calls = []

    class Repo(_StubSqlRepo):
        async def flow(self, **arguments):
            calls.append(arguments)
            start, end, _ = resolve_period_bounds(
                period=arguments["period"],
                as_of=arguments["as_of"],
                start_date=arguments["start_date"],
                end_date=arguments["end_date"],
            )
            assert (start, end) == (date(2026, 4, 1), date(2026, 9, 30))
            assert arguments["group_by"] == "month"
            return {
                "period": arguments["period"],
                "currency": "HKD",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "total_income": "60",
                "total_expense": "60",
                "categories": [],
                "sources": [],
                "trend": [
                    {"period": f"2026-{month:02d}", "amount": "10"}
                    for month in range(4, 10)
                ],
            }

        get_income_by_period = flow
        get_expenses_by_period = flow

    bundle = await _query_bundle(
        Repo(),
        view,
        {"as_of": "2026-10-15", "period": "last_6_complete_months"},
    )
    assert len(calls) == 1
    assert len(bundle["items"][view]["rows"]) == 6
    assert bundle["items"][view]["scope"]["start_date"] == "2026-04-01"
    assert bundle["items"][view]["scope"]["end_date"] == "2026-09-30"


def test_flow_parameters_never_accept_ignored_or_ambiguous_periods():
    from vestry.vql.parameters import (
        Cashflow,
        FlowCategories,
        FlowTotal,
        FlowTrend,
        Health,
    )

    for model in (FlowTotal, FlowCategories, FlowTrend, Cashflow, Health):
        with pytest.raises(ValidationError, match="trailing_months"):
            model(as_of="2026-10-15", trailing_months=6)
        with pytest.raises(ValidationError, match="required together"):
            model(as_of="2026-10-15", start_date="2026-04-01")
        with pytest.raises(ValidationError, match="Dates must satisfy"):
            model(as_of="2026-10-15", start_date="2026-04-01", end_date="2026-11-01")
        resolved = model(
            as_of="2026-10-15", start_date="2026-04-01", end_date="2026-09-30"
        )
        assert resolved.period == "custom"


@pytest.mark.parametrize(
    "model_name", ["Health", "Cashflow", "FlowTotal", "FlowCategories", "FlowTrend"]
)
@pytest.mark.parametrize(
    "period,start,end",
    [
        ("last_3_complete_months", "2026-07-01", "2026-09-30"),
        ("last_3_months", "2026-08-01", "2026-10-17"),
        ("last_year", "2025-01-01", "2025-12-31"),
        ("last_12_months", "2025-11-01", "2026-10-17"),
        ("this_month", "2026-10-01", "2026-10-17"),
        ("ytd", "2026-01-01", "2026-10-17"),
    ],
)
async def test_financial_period_contract_has_one_calendar_meaning(
    model_name, period, start, end
):
    from vestry.vql import parameters

    args = getattr(parameters, model_name)(as_of="2026-10-17", period=period)
    window = await _StubSqlRepo().resolve_cashflow_window(
        **{
            name: getattr(args, name)
            for name in ("period", "as_of", "start_date", "end_date")
        }
    )
    assert (window.start_date.isoformat(), window.end_date.isoformat()) == (start, end)
    assert window.is_partial("2026-10") == (end == "2026-10-17")
