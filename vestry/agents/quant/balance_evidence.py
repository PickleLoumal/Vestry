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


# ---------------------------------------------------------------------------
# Balance (used by quant_get_balance exclusively — deep_scan no longer emits these)
# ---------------------------------------------------------------------------


def extract_balance_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    bal = payload.get("balance")
    if not isinstance(bal, dict):
        return _materialize_observations(rows)

    currency = str(bal.get("currency") or _payload_currency(payload))

    nw = _coerce_decimal(bal.get("net_worth"))
    if nw is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Net Worth",
                "numeric_value": nw,
                "display_value": _fmt_currency(nw, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.net_worth",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "net_worth"},
            }
        )

    ta = _coerce_decimal(bal.get("total_assets"))
    if ta is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Total Assets",
                "numeric_value": ta,
                "display_value": _fmt_currency(ta, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.total_assets",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "total_assets"},
            }
        )

    tl = _coerce_decimal(bal.get("total_liabilities"))
    if tl is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Total Liabilities",
                "numeric_value": tl,
                "display_value": _fmt_currency(tl, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.total_liabilities",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "total_liabilities"},
            }
        )

    la = _coerce_decimal(bal.get("liquid_assets"))
    if la is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Liquid Assets",
                "numeric_value": la,
                "display_value": _fmt_currency(la, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.liquid_assets",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "liquid_assets"},
            }
        )

    structure = bal.get("financial_structure")
    commitments = _coerce_decimal(
        structure.get("installment_commitments")
        if isinstance(structure, dict)
        else None
    )
    if commitments is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Installment Commitments",
                "numeric_value": commitments,
                "display_value": _fmt_currency(commitments, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.financial_structure.installment_commitments",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "installment_commitments"},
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
