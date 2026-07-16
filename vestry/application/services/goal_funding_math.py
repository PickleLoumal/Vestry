"""Pure allocation rules for savings-goal funding provenance."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_DOWN, Decimal

DEFAULT_QUANTUM = Decimal("0.01")
ZERO = Decimal(0)


def allocate_proportional_release(
    source_balances: Mapping[str, Decimal],
    release_amount: Decimal,
    *,
    quantum: Decimal = DEFAULT_QUANTUM,
) -> dict[str, Decimal]:
    """Allocate a release without losing the funding currency's smallest unit.

    Each source is reduced in proportion to its remaining provenance balance.
    Smallest-unit floors are calculated first, then leftover units go to the
    largest fractional remainders. Equal remainders are resolved by source ID,
    so the same inputs always produce the same journal split.
    """

    if not source_balances:
        raise ValueError("at least one source balance is required")
    if not quantum.is_finite() or quantum <= ZERO:
        raise ValueError("currency quantum must be finite and positive")

    balances: dict[str, Decimal] = {}
    for source_id, balance in source_balances.items():
        if not source_id.strip():
            raise ValueError("source IDs must not be blank")
        if not balance.is_finite():
            raise ValueError("source balances must be finite")
        if balance < ZERO:
            raise ValueError("source balances must be non-negative")
        if balance != balance.quantize(quantum):
            raise ValueError("source balances must match the currency precision")
        balances[source_id] = balance.quantize(quantum)

    if not release_amount.is_finite():
        raise ValueError("release amount must be finite")
    if release_amount <= ZERO:
        raise ValueError("release amount must be positive")
    if release_amount != release_amount.quantize(quantum):
        raise ValueError("release amount must match the currency precision")

    release = release_amount.quantize(quantum)
    total = sum(balances.values(), start=ZERO)
    if release > total:
        raise ValueError("release amount exceeds total source balance")

    allocations: dict[str, Decimal] = {}
    remainders: dict[str, Decimal] = {}
    for source_id, balance in balances.items():
        exact_share = release * balance / total
        smallest_unit_share = exact_share.quantize(quantum, rounding=ROUND_DOWN)
        allocations[source_id] = smallest_unit_share
        remainders[source_id] = exact_share - smallest_unit_share

    allocated = sum(allocations.values(), start=ZERO)
    leftover_units = int((release - allocated) / quantum)
    ranked_sources = sorted(
        balances,
        key=lambda source_id: (-remainders[source_id], source_id),
    )
    for source_id in ranked_sources[:leftover_units]:
        allocations[source_id] += quantum

    return {
        source_id: allocations[source_id]
        for source_id in sorted(allocations)
    }
