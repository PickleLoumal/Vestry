from __future__ import annotations

from datetime import date

import pytest

from vestry.attribution.scope import (
    formula_scope_payload,
    scope_fingerprint,
    scope_payload_with_fingerprint,
)
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import CashFlowWindow


def test_formula_scope_accepts_valid_legacy_fingerprint_prefix() -> None:
    scope = FinancialAnalysisScope.create(
        ledger_id="ledger-legacy",
        window=CashFlowWindow.resolve(
            mode="complete_months",
            months=3,
            as_of=date(2026, 7, 28),
        ),
        reporting_currency="HKD",
        timezone="Asia/Hong_Kong",
    )
    scope_metadata = scope.metadata()

    derived_scope = formula_scope_payload([scope_metadata], relation="same_scope")

    assert derived_scope is not None
    assert len(scope_metadata["scope_fingerprint"]) == 24
    assert derived_scope["scope_fingerprint"] == scope_fingerprint(derived_scope)


def test_formula_scope_rejects_mismatched_legacy_fingerprint_prefix() -> None:
    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-legacy",
            "entity_scope": "ledger:ledger-legacy",
            "range": "2026-07",
        },
        digest_length=24,
    )
    scope["scope_fingerprint"] = "0" * 24

    with pytest.raises(ValueError, match="fingerprint is invalid"):
        formula_scope_payload([scope], relation="same_scope")


def test_formula_scope_rejects_undersized_fingerprint_prefix() -> None:
    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-legacy",
            "entity_scope": "ledger:ledger-legacy",
            "range": "2026-07",
        },
        digest_length=12,
    )

    with pytest.raises(ValueError, match="fingerprint is invalid"):
        formula_scope_payload([scope], relation="same_scope")
