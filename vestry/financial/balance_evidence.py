"""
Canonical evidence extractors for account, market, macro, and FX reads.

Each extractor takes a normalized payload dict and returns structured value
candidates consumed by the attribution evidence adapter.
"""

from __future__ import annotations

from typing import Any

from vestry.attribution.financial_evidence import (
    coerce_finite_decimal as _coerce_decimal,
)
from vestry.attribution.financial_evidence import (
    format_currency as _fmt_currency,
)
from vestry.attribution.financial_evidence import (
    materialize_financial_observations as _materialize_observations,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)


def _payload_currency(payload: dict[str, Any]) -> str:
    return (
        str(
            payload.get("reporting_currency")
            or payload.get("currency")
            or payload.get("base_currency")
            or ""
        )
        .strip()
        .upper()
    )


def extract_balance_evidence(
    payload: dict[str, Any], *, balance_path: tuple[str, ...] = ("balance",)
) -> list[EvidenceObservation]:
    """Project the same canonical position fields from a balance or full scan."""
    balance: Any = payload
    for part in balance_path:
        balance = balance.get(part) if isinstance(balance, dict) else None
    if not isinstance(balance, dict):
        return []
    if (balance.get("coverage") or {}).get("availability") == "unavailable":
        return []
    currency = str(
        balance.get("currency")
        or balance.get("reporting_currency")
        or _payload_currency(payload)
    )
    scope = payload.get("query_scope") or {}
    as_of = scope.get("as_of") if isinstance(scope, dict) else None
    fields = [
        ("net_worth", "Net Worth"),
        ("total_assets", "Total Assets"),
        ("total_liabilities", "Total Liabilities"),
        ("liquid_assets", "Liquid Assets"),
        ("financial_structure.liquid_assets", "Liquid Assets"),
        ("financial_structure.mortgage_debt", "Mortgage Debt"),
        ("financial_structure.other_debt", "Other Debt"),
        (
            "financial_structure.liquidity_coverage.liquid_assets",
            "Coverage Liquid Assets",
        ),
        (
            "financial_structure.liquidity_coverage.average_monthly_expense",
            "Coverage Average Monthly Expense",
        ),
        (
            "financial_structure.installment_commitments",
            "Outstanding installments (all due dates)",
        ),
    ]
    rows = []
    for field, label in fields:
        value: Any = balance
        for part in field.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        amount = _coerce_decimal(value)
        if amount is None:
            continue
        per_unit = "month" if field.endswith("average_monthly_expense") else None
        rows.append(
            {
                "source": "ledger",
                "kind": "metric",
                "label": label,
                "numeric_value": amount,
                "display_value": _fmt_currency(amount, currency, per_unit=per_unit),
                "unit": "currency",
                "currency": currency,
                "per_unit": per_unit,
                "scope": "user_financial",
                "locator": ".".join((*balance_path, field)),
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "temporal_scope": as_of,
                "period_id": as_of,
                "metadata": {"metric_type": field.rsplit(".", 1)[-1]},
            }
        )
    for position, account in enumerate(balance.get("assets_breakdown") or []):
        if not isinstance(account, dict):
            continue
        amount = _coerce_decimal(account.get("value"))
        if amount is None:
            continue
        rows.append(
            {
                "source": "ledger",
                "kind": "metric",
                "label": f"{account['name']} asset position",
                "numeric_value": amount,
                "display_value": _fmt_currency(amount, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": ".".join(
                    (*balance_path, "assets_breakdown", str(position), "value")
                ),
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "temporal_scope": as_of,
                "period_id": as_of,
                "entity_scope": f"account:{account['account_id']}"
                if account.get("account_id")
                else None,
                "metadata": {
                    "metric_type": "account_asset_position",
                    **(
                        {
                            "included_in_liquid_assets": (
                                account["account_type"] == "asset"
                                and account["is_liquid"]
                            ),
                        }
                        if account.get("account_type") is not None
                        else {}
                    ),
                    **{
                        key: account[key]
                        for key in (
                            "account_id",
                            "account_type",
                            "account_currency",
                            "is_liquid",
                            "debt_class",
                        )
                        if account.get(key) is not None
                    },
                },
            }
        )
    for position, item in enumerate(balance.get("positions") or []):
        for field in (
            "source_contribution",
            "asset_amount",
            "liability_amount",
            "net_worth_contribution",
        ):
            amount = _coerce_decimal(item[field])
            currency_field = (
                "source_currency" if field == "source_contribution" else "currency"
            )
            field_currency = item[currency_field]
            rows.append(
                {
                    "source": "ledger",
                    "kind": "metric",
                    "label": f"{item['name']} {field.replace('_', ' ')}",
                    "numeric_value": amount,
                    "display_value": _fmt_currency(amount, field_currency),
                    "unit": "currency",
                    "currency": field_currency,
                    "scope": "user_financial",
                    "locator": ".".join(
                        (*balance_path, "positions", str(position), field)
                    ),
                    "api_endpoint": "ledger_sql/get_net_worth",
                    "group": "balance",
                    "temporal_scope": as_of,
                    "period_id": as_of,
                    "entity_scope": item["position_id"],
                    "metadata": {
                        "metric_type": field,
                        "source_currency_locator": ".".join(
                            (*balance_path, "positions", str(position), currency_field)
                        ),
                        **{
                            key: item[key]
                            for key in (
                                "position_id",
                                "position_kind",
                                "account_id",
                                "installment_id",
                                "account_type",
                                "is_liquid",
                                "debt_class",
                                "included_in_liquid_assets",
                            )
                        },
                    },
                }
            )
    return _materialize_observations(rows)


# ---------------------------------------------------------------------------
__all__ = [
    "extract_balance_evidence",
]
