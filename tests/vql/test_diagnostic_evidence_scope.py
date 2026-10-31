from vestry.application.services.ledger_diagnostic_evidence import (
    extract_diagnostic_evidence,
)


def test_history_evidence_uses_measured_period_and_account():
    output = {
        "as_of": "2026-10-26",
        "summary": {},
        "monthly_coverage": [
            {"period": period, "transaction_count": 20, "import_count": 10}
            for period in ("2026-06", "2026-07")
        ],
        "account_coverage": [
            {
                "account_id": identity,
                "name": identity,
                "opening_balance": "100.00",
                "opening_balance_as_of": opening_date,
                "currency": "HKD",
            }
            for identity, opening_date in (("a", "2025-01-01"), ("b", "2026-02-01"))
        ],
        "repair_candidate": {
            "accounts": [
                {
                    "account_id": identity,
                    "account_name": identity,
                    "currency": "HKD",
                    "import_delta": "100.00",
                    "compensation_delta": "-100.00",
                    "import_count": 10,
                    "compensation_count": 10,
                }
                for identity in ("a", "b")
            ]
        },
    }
    facts = {item.locator: item for item in extract_diagnostic_evidence(output)}
    for index, period in enumerate(("2026-06", "2026-07")):
        for metric in ("transaction_count", "import_count"):
            fact = facts[f"monthly_coverage.{index}.{metric}"]
            assert fact.temporal_scope == period
            assert fact.measure == metric
    for index, (identity, opening_date) in enumerate(
        (("a", "2025-01-01"), ("b", "2026-02-01"))
    ):
        opening = facts[f"account_coverage.{index}.opening_balance"]
        assert opening.temporal_scope == opening_date
        assert opening.entity_scope == f"account:{identity}"
        assert opening.measure == "opening_balance"
        for metric in ("import_count", "compensation_count"):
            fact = facts[f"repair_candidate.accounts.{index}.{metric}"]
            assert fact.entity_scope == f"account:{identity}"
            assert fact.measure == metric
