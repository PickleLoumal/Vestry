"""Financial meaning is declared before values or evidence are materialized."""

from decimal import Decimal

from vestry.agents.quant.models import CashFlowItem
from vestry.application.services.vql import build_catalog


def test_financial_catalog_declares_amounts_rates_and_durations_before_execution():
    catalog = build_catalog(None)
    amounts = catalog.resolve("financial", "cashflow")
    summary = catalog.resolve("financial", "cashflow_summary")
    health = catalog.resolve("financial", "health")
    for field in ("income", "expense", "net"):
        amount = amounts.columns[field]
        rate = summary.columns[f"monthly_average.{field}"]
        assert amount["type"] == rate["type"] == "quantity"
        assert amount["currency_field"] == rate["currency_field"] == "currency"
        assert "per_unit" not in amount
        assert rate["per_unit"] == "month"
        assert "anyOf" not in amount and "anyOf" not in rate
    assert summary.columns["month_count"]["unit"] == "month"
    assert health.columns["month_count"] == summary.columns["month_count"]
    assert health.columns["avg_monthly_income"]["per_unit"] == "month"
    assert health.columns["savings_rate_percent"]["unit"] == "percent"
    assert health.columns["savings_rate_ratio"]["unit"] == "ratio"
    assert health.columns["zero_income_coverage_months"]["unit"] == "month"
    for relation in (amounts, summary, health):
        parent = next(p for p in relation.parents if p.name == "currency")
        assert (parent.rows, parent.field, parent.key) == (
            "",
            "reporting_currency",
            False,
        )


def test_position_source_currency_and_reporting_currency_are_distinct():
    from vestry.agents.quant.models import AssetBreakdownItem
    from vestry.data_contract import columns_for_model

    columns = build_catalog(None).resolve("financial", "positions").columns
    assert columns["source_contribution"]["currency_field"] == "source_currency"
    for field in ("asset_amount", "liability_amount", "net_worth_contribution"):
        assert columns[field]["currency_field"] == "currency"
    assert columns_for_model(AssetBreakdownItem)["allocation"]["unit"] == "ratio"


def test_quantity_metadata_does_not_change_wire_values_or_literal_fields():
    value = Decimal("9007199254740993.123456")
    row = CashFlowItem(
        period="2026-01",
        income=value,
        expense=0,
        net=value,
        is_partial=False,
        transaction_count=1,
    )
    assert row.income is value
    assert row.model_dump(mode="json")["income"] == str(value)
    wire = row.model_dump(mode="json")
    assert CashFlowItem.model_validate({**wire, "income": 12.25}).income == 12.25
    assert CashFlowItem.model_validate(wire).income == str(value)
    columns = build_catalog(None).resolve("financial", "cashflow").columns
    assert columns["period"]["type"] == "string"
    assert columns["transaction_count"]["unit"] == "count"
