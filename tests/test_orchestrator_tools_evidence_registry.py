"""Focused registry and evidence tests for canonical financial reads."""

from __future__ import annotations

import inspect
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
from vestry.agents.ledger.evidence import extract_budget_history_evidence
from vestry.agents.quant.balance_evidence import (
    extract_balance_evidence,
)
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observation_to_evidence,
)
from vestry.market.evidence import (
    extract_fx_rate_evidence,
    extract_macro_evidence,
    extract_market_evidence,
    extract_market_history_evidence,
)
from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
from vestry.orchestrator.tools.evidence import (
    TOOL_EVIDENCE_CONFIGS,
    ToolEvidenceConfig,
    _attach_evidence,
)
from vestry.orchestrator.tools.registry import create_tool_registry


def _function_names_from_registry(tools: list[dict]) -> set[str]:
    return {tool["name"] for tool in tools if tool.get("type") == "function"}


@pytest.fixture
def empty_registry():
    from vestry.agents.ledger.tools import create_default_proposal_service

    return compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=create_default_proposal_service(
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
            ),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )


def test_tool_evidence_configs_reference_registered_tools(empty_registry) -> None:
    proposal_names = {
        tool.name
        for tool in empty_registry.tool_defs
        if tool.display.interaction_kind == "proposal"
    }
    registered_names = {tool.name for tool in empty_registry.tool_defs}

    assert set(TOOL_EVIDENCE_CONFIGS) <= registered_names
    for name in proposal_names & set(TOOL_EVIDENCE_CONFIGS):
        assert empty_registry.get_tool_def(name).results.model_view == "interaction_ref"
        assert TOOL_EVIDENCE_CONFIGS[name].extractors
    # Search lives in the proposal factory, but owns no proposal interaction.
    search = empty_registry.get_tool_def("subscription_search")
    assert search.display.capability_kind == "search"
    assert search.display.interaction_kind == "none"
    assert "subscription_search" in TOOL_EVIDENCE_CONFIGS


def test_every_configured_tool_has_a_definition(empty_registry) -> None:
    for name in TOOL_EVIDENCE_CONFIGS:
        assert empty_registry.get_tool_def(name) is not None


def test_budget_history_read_is_searchable_and_evidence_backed(empty_registry) -> None:
    direct_names = _function_names_from_registry(empty_registry.provider_tools())
    tool = empty_registry.get_tool_def("budget_history_read")

    assert "budget_history_read" not in direct_names
    assert "budget_history_read" in empty_registry.handlers
    assert tool.catalog.exposure == "searchable"
    assert tool.display.group == "budget"
    assert tool.display.capability_kind == "read"
    assert TOOL_EVIDENCE_CONFIGS["budget_history_read"].extractors == (
        extract_budget_history_evidence,
    )
    assert TOOL_EVIDENCE_CONFIGS["budget_history_read"].source_override == "ledger"


def test_tool_evidence_config_supports_source_override() -> None:
    assert "source_override" in inspect.signature(ToolEvidenceConfig).parameters


def test_attach_evidence_applies_configured_source_override() -> None:
    config = ToolEvidenceConfig(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="quant",
                    kind="metric",
                    label="Observation",
                    display_value="1",
                    locator="value",
                )
            ],
        ),
        source_override="market",
    )
    previous = TOOL_EVIDENCE_CONFIGS.get("__override_test__")
    TOOL_EVIDENCE_CONFIGS["__override_test__"] = config
    try:
        output = _attach_evidence(
            "__override_test__",
            {"value": "1"},
        )
    finally:
        if previous is None:
            TOOL_EVIDENCE_CONFIGS.pop("__override_test__", None)
        else:
            TOOL_EVIDENCE_CONFIGS["__override_test__"] = previous

    assert {item["source"] for item in output["evidence"]} == {"market"}


def test_deep_scan_publishes_cashflow_and_balance_evidence() -> None:
    output = _attach_evidence(
        "quant_deep_scan",
        {
            "reporting_currency": "HKD",
            "report": {
                "metrics": {
                    "net_worth": {
                        "net_worth": 92_214.0,
                        "total_assets": 95_959.0,
                        "total_liabilities": 3_745.0,
                    },
                    "survival_runway": {
                        "months": 4.0,
                        "monthly_net_burn": 3_000.0,
                    },
                    "burn_rate": {
                        "mean": 3_610.0,
                        "median": 3_500.0,
                        "std": 100.0,
                        "mad": 80.0,
                    },
                    "avg_monthly_income": 37_560.0,
                    "avg_monthly_expense": 33_509.0,
                    "avg_monthly_net_flow": 4_051.0,
                    "savings_rate_percent": 10.8,
                },
                "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
            },
        },
    )

    labels = {item["label"] for item in output["evidence"]}
    assert "Burn Rate" in labels
    assert "Net-Burn Runway (3-mo)" in labels
    balances = {
        item["label"]: item
        for item in output["evidence"]
        if item["label"] in {"Net Worth", "Total Assets", "Total Liabilities"}
    }
    assert set(balances) == {"Net Worth", "Total Assets", "Total Liabilities"}
    for label, field, amount in (
        ("Net Worth", "net_worth", "92214"),
        ("Total Assets", "total_assets", "95959"),
        ("Total Liabilities", "total_liabilities", "3745"),
    ):
        item = balances[label]
        assert item["locator"] == f"report.metrics.net_worth.{field}"
        assert Decimal(item["quantity"]["decimal_value"]) == Decimal(amount)
        assert item["quantity"]["currency"] == "HKD"
    assert (
        "Liquid Assets (Ledger Classification)" not in labels
    )  # No liquid-assets value was supplied.


def test_cashflow_summary_evidence_carries_window_semantics() -> None:
    rows = extract_quant_evidence(
        {
            "reporting_currency": "HKD",
            "report": {
                "metrics": {
                    "avg_monthly_income": 37_560.0,
                    "avg_monthly_expense": 33_509.0,
                    "avg_monthly_net_flow": 4_051.0,
                    "savings_rate_percent": 10.8,
                },
                "meta": {"query_type": "deep_scan", "cash_flow_months": 6},
            },
        }
    )
    by_label = {row.label: row for row in rows}

    assert by_label["Avg Monthly Income"].metadata == {
        "metric_type": "avg_monthly_income",
        "period": "last_6_months",
    }
    assert by_label["Savings Rate (6-mo)"].display_value == "10.80%"
    assert by_label["Avg Monthly Income"].per_unit == "month"
    month_count = by_label.pop("Cash Flow Complete Calendar Months")
    assert month_count.numeric_value == Decimal("6")
    assert month_count.locator == "report.meta.cash_flow_months"
    assert month_count.temporal_scope is None  # No actual date window was supplied.
    assert all(row.temporal_scope == "last_6_months" for row in by_label.values())


def test_budget_history_evidence_exposes_raw_monthly_amounts() -> None:
    rows = extract_budget_history_evidence(
        {
            "reporting_currency": "HKD",
            "budget_history": {
                "currency": "HKD",
                "start_date": "2026-05-01",
                "end_date": "2026-06-30",
                "categories": [
                    {
                        "category": "Dining",
                        "category_id": "cat-dining",
                        "monthly_amounts": {
                            "2026-05": "1200.00",
                            "2026-06": "900.00",
                        },
                    }
                ],
            },
        }
    )

    assert [row.numeric_value for row in rows] == [
        Decimal("1200.00"),
        Decimal("900.00"),
    ]
    assert {row.temporal_scope for row in rows} == {"2026-05", "2026-06"}
    assert all(
        row.metadata["metric_type"] == "budget_category_monthly_amount" for row in rows
    )
    assert all(
        observation_to_evidence(row, source_revision="ledger-snapshot").kind == "fact"
        for row in rows
    )


def test_income_and_expense_shares_have_replayable_decimal_formulas() -> None:
    income_share = Decimal("84000.00") / Decimal("92500.00") * 100
    expense_share = Decimal("12197.56") / Decimal("105151.36") * 100
    rows = extract_quant_evidence(
        {
            "income_breakdown": {
                "currency": "HKD",
                "start_date": "2026-05-01",
                "end_date": "2026-07-21",
                "total_income": "92500.00",
                "sources": [
                    {
                        "name": "Salary",
                        "amount": "84000.00",
                        "percentage": str(income_share),
                    }
                ],
            },
            "expense_breakdown": {
                "currency": "HKD",
                "start_date": "2026-05-01",
                "end_date": "2026-07-21",
                "total_expense": "105151.36",
                "categories": [
                    {
                        "name": "Groceries",
                        "amount": "12197.56",
                        "percentage": str(expense_share),
                    }
                ],
            },
        }
    )
    shares = [
        row for row in rows if row.label.startswith(("Income Share", "Expense Share"))
    ]

    assert {row.display_value for row in shares} == {"90.8%", "11.6%"}
    assert {row.numeric_value for row in shares} == {income_share, expense_share}
    assert all(
        row.derivation and row.derivation.expression == "x0 / x1 * 100"
        for row in shares
    )


def test_balance_evidence_is_owned_by_balance_read() -> None:
    rows = extract_balance_evidence(
        {
            "balance": {
                "net_worth": 92_214.0,
                "total_assets": 95_959.0,
                "total_liabilities": 3_745.0,
                "liquid_assets": 50_000.0,
                "currency": "HKD",
            }
        }
    )

    assert {row.label for row in rows} == {
        "Net Worth",
        "Total Assets",
        "Total Liabilities",
        "Liquid Assets (Ledger Classification)",
    }
    assert all(row.source == "quant" for row in rows)


def test_market_read_extractors_emit_canonical_observations() -> None:
    snapshot_rows = extract_market_evidence(
        {
            "market_data": {
                "TSLA": {
                    "price": 361.83,
                    "currency": "USD",
                    "change_percent": 1.52,
                    "source_url": "https://example.com/tsla",
                }
            }
        }
    )
    history_rows = extract_market_history_evidence(
        {
            "history_summary": {
                "TSLA": {
                    "period": "3mo",
                    "period_return_percent": 12.5,
                    "currency": "USD",
                }
            }
        }
    )
    assert {row.label for row in snapshot_rows} == {"TSLA Price", "TSLA Change %"}
    assert history_rows[0].label == "TSLA 3mo Period Return"
    assert all(row.source == "market" for row in snapshot_rows + history_rows)


def test_macro_and_fx_evidence_preserve_units_and_identity() -> None:
    macro_rows = extract_macro_evidence(
        {
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.025,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                }
            ],
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": [],
        }
    )
    fx_rows = extract_fx_rate_evidence(
        {
            "base_currency": "CNY",
            "quote_currency": "HKD",
            "rate": "1.165909",
            "availability": "available",
        }
    )

    assert macro_rows[0].numeric_value == Decimal("2.500")
    assert macro_rows[0].temporal_scope == "2026-07-01"
    assert fx_rows[0].currency == "HKD"
    assert fx_rows[0].per_unit == "CNY"
    assert fx_rows[0].display_value == "1.165909 HKD/CNY"
