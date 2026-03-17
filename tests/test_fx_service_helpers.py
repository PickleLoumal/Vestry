from __future__ import annotations

from decimal import Decimal

from vestry.ledger.repositories.fx import resolve_rate_from_snapshot


def test_resolve_rate_from_snapshot_supports_direct_inverse_and_via_base() -> None:
    snapshot = {
        ("USD", "HKD"): Decimal("7.8"),
        ("HKD", "JPY"): Decimal("19.6078431373"),
    }

    assert resolve_rate_from_snapshot(
        from_currency="USD",
        to_currency="HKD",
        ledger_base_currency="HKD",
        rate_snapshot=snapshot,
    ) == Decimal("7.8")

    assert resolve_rate_from_snapshot(
        from_currency="HKD",
        to_currency="USD",
        ledger_base_currency="HKD",
        rate_snapshot=snapshot,
    ) == Decimal("0.1282051282")

    assert resolve_rate_from_snapshot(
        from_currency="USD",
        to_currency="JPY",
        ledger_base_currency="HKD",
        rate_snapshot=snapshot,
    ) == Decimal("152.9411764709")

    assert resolve_rate_from_snapshot(
        from_currency="JPY",
        to_currency="USD",
        ledger_base_currency="USD",
        rate_snapshot=snapshot,
    ) == Decimal("0.0065384615")
