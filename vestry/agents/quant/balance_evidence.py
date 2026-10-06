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
from vestry.ledger.account_classification import is_liquid_asset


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
        (
            "liquid_assets"
            if "liquid_assets" in balance
            else "financial_structure.liquid_assets",
            "Liquid Assets (Ledger Classification)",
        ),
        ("financial_structure.cash_assets", "Classified Cash Assets"),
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
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": label,
                "numeric_value": amount,
                "display_value": _fmt_currency(amount, currency),
                "unit": "currency",
                "currency": currency,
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
                "source": "quant",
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
                "metadata": {
                    "metric_type": "account_asset_position",
                    **(
                        {
                            "included_in_liquid_assets": (
                                account["account_type"] == "asset"
                                and is_liquid_asset(account.get("liquidity_class"))
                            ),
                            "included_in_cash_assets": (
                                account["account_type"] == "asset"
                                and account.get("liquidity_class") == "cash"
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
                            "liquidity_class",
                            "debt_class",
                        )
                        if account.get(key) is not None
                    },
                },
            }
        )
    return _materialize_observations(rows)


def extract_account_snapshot_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    account = payload.get("account")
    if not isinstance(account, dict):
        return []

    balance = _coerce_decimal(account.get("current_balance"))
    if balance is None:
        return []

    currency = str(account.get("currency_code") or "")
    name = str(account.get("name") or "Account")
    return _materialize_observations(
        [
            {
                "source": "quant",
                "kind": "metric",
                "label": f"{name} balance",
                "numeric_value": balance,
                "display_value": _fmt_currency(balance, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "account.current_balance",
                "api_endpoint": "ledger_sql/get_account_snapshot",
            }
        ]
    )


# ---------------------------------------------------------------------------
__all__ = [
    "extract_account_snapshot_evidence",
    "extract_balance_evidence",
]
