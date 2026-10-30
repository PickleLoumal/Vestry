"""Canonical evidence over a ledger history diagnosis and rollback rehearsal."""

from vestry.application.services.ledger_evidence import (
    _add_currency_evidence,
    _add_scalar_evidence,
)
from vestry.attribution.tool_evidence import materialize_observations


def extract_diagnostic_evidence(output):
    rows = []
    for i, account in enumerate(output["account_coverage"]):
        _add_currency_evidence(
            rows,
            label=f"{account['name']} recorded opening balance",
            value=account["opening_balance"],
            currency=account["currency"],
            locator=f"account_coverage.{i}.opening_balance",
            api_endpoint="ledger/history",
            calculation_method=(
                "Recorded opening balance observation; not current balance"
            ),
            group="ledger_history",
            entity_scope=f"account:{account['account_id']}",
            temporal_scope=account["opening_balance_as_of"],
            measure="opening_balance",
        )
    for key, value in output["summary"].items():
        if isinstance(value, int):
            _add_scalar_evidence(
                rows,
                label=key,
                value=value,
                display_value=str(value),
                unit="count",
                locator=f"summary.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count of scoped canonical snapshot records",
                group="ledger_diagnostics",
            )
    for i, month in enumerate(output["monthly_coverage"]):
        for key in ("transaction_count", "import_count"):
            _add_scalar_evidence(
                rows,
                label=f"{month['period']} {key}",
                value=month[key],
                display_value=str(month[key]),
                unit="count",
                locator=f"monthly_coverage.{i}.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count by business month",
                group="ledger_diagnostics",
                temporal_scope=month["period"],
                measure=key,
            )
    preview = output.get("preview") or {}
    for phase in ("monthly_before", "monthly_after"):
        for i, month in enumerate(preview.get(phase, [])):
            _add_currency_evidence(
                rows,
                label=f"{month['as_of']} {phase} net worth",
                value=month["net_worth"],
                currency=month["reporting_currency"],
                locator=f"preview.{phase}.{i}.net_worth",
                api_endpoint="ledger/diagnostics",
                calculation_method=(
                    "Canonical position series in rollback-only repair rehearsal"
                ),
                group="ledger_diagnostics",
                temporal_scope=month["as_of"],
                metadata={
                    "metric_type": "net_worth",
                    "basis": "reconstructed"
                    if phase == "monthly_after"
                    else "recorded",
                },
            )
    for i, account in enumerate(
        (output.get("repair_candidate") or {}).get("accounts", [])
    ):
        for key in ("import_delta", "compensation_delta"):
            _add_currency_evidence(
                rows,
                label=f"{account['account_name']} {key}",
                value=account[key],
                currency=account["currency"],
                locator=f"repair_candidate.accounts.{i}.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Exact native posting sum",
                group="ledger_diagnostics",
                entity_scope=f"account:{account['account_id']}",
            )
        for key in ("import_count", "compensation_count"):
            _add_scalar_evidence(
                rows,
                label=f"{account['account_name']} {key}",
                value=account[key],
                display_value=str(account[key]),
                unit="count",
                locator=f"repair_candidate.accounts.{i}.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count of paired candidate records",
                group="ledger_diagnostics",
                entity_scope=f"account:{account['account_id']}",
                measure=key,
            )
    for key in ("voided_transaction_count", "account_count"):
        value = preview.get("verification", {}).get(key)
        if value is not None:
            _add_scalar_evidence(
                rows,
                label=key,
                value=value,
                display_value=str(value),
                unit="count",
                locator=f"preview.verification.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count of verified replay effects",
                group="ledger_diagnostics",
            )
    return materialize_observations(rows)
