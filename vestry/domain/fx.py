"""Currency-rate paths and rounding, independent of storage and query transport."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal


class MissingFxRatesError(ValueError):
    """Raised when exact aggregation cannot continue because FX rates are absent."""

    def __init__(self, missing_fx_rates: list[dict[str, str]]) -> None:
        self.missing_fx_rates = missing_fx_rates
        pairs = ", ".join(f"{item['from']}/{item['to']}" for item in missing_fx_rates)
        super().__init__(f"Missing FX rates: {pairs}")


@dataclass(frozen=True)
class FxRatePath:
    """The selected observations and operations, shared by values and proofs."""

    pair: tuple[str, str] | None = None
    inverse: bool = False
    legs: tuple[FxRatePath, ...] = ()

    def evaluate(self, snapshot):
        if self.pair is not None:
            value = snapshot[self.pair]
            value = Decimal(1) / value if self.inverse else value
        elif self.legs:
            left, right = self.legs
            value = left.evaluate(snapshot) * right.evaluate(snapshot)
        else:
            return Decimal(1)
        return value.quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)

    def expression(self, inputs):
        """Render the selected path with caller-owned observation variables."""
        if self.pair is not None:
            value = inputs(self.pair)
            value = f"1/{value}" if self.inverse else value
        elif self.legs:
            left, right = self.legs
            value = f"{left.expression(inputs)}*{right.expression(inputs)}"
        else:
            return "1"
        return f"round({value},10)"


def resolve_rate_from_snapshot(
    *,
    from_currency: str,
    to_currency: str,
    reporting_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
) -> Decimal:
    return resolve_rate_path(
        from_currency=from_currency,
        to_currency=to_currency,
        reporting_currency=reporting_currency,
        rate_snapshot=rate_snapshot,
    ).evaluate(rate_snapshot)


def resolve_rate_path(*, from_currency, to_currency, reporting_currency, rate_snapshot):
    return _resolve_rate_path(
        from_currency=from_currency.upper(),
        to_currency=to_currency.upper(),
        reporting_currency=reporting_currency.upper(),
        rate_snapshot=rate_snapshot,
        visited=set(),
        allow_alternatives=True,
    )


def _resolve_rate_path(
    *,
    from_currency,
    to_currency,
    reporting_currency,
    rate_snapshot,
    visited,
    allow_alternatives,
):
    if from_currency == to_currency:
        return FxRatePath()
    pair = (from_currency, to_currency)
    if rate_snapshot.get(pair) is not None:
        return FxRatePath(pair=pair)
    inverse = (to_currency, from_currency)
    if rate_snapshot.get(inverse) is not None:
        return FxRatePath(pair=inverse, inverse=True)

    candidates = []
    if reporting_currency not in {from_currency, to_currency}:
        candidates.append(reporting_currency)
    if allow_alternatives:
        candidates.extend(
            sorted(
                {
                    currency
                    for pair in rate_snapshot
                    for currency in pair
                    if currency not in {from_currency, to_currency, reporting_currency}
                }
            )
        )
    next_visited = visited | {from_currency}
    for intermediary in candidates:
        if intermediary in next_visited:
            continue
        try:
            left = _resolve_rate_path(
                from_currency=from_currency,
                to_currency=intermediary,
                reporting_currency=reporting_currency,
                rate_snapshot=rate_snapshot,
                visited=next_visited,
                allow_alternatives=False,
            )
            right = _resolve_rate_path(
                from_currency=intermediary,
                to_currency=to_currency,
                reporting_currency=reporting_currency,
                rate_snapshot=rate_snapshot,
                visited=next_visited | {intermediary},
                allow_alternatives=False,
            )
            return FxRatePath(legs=(left, right))
        except MissingFxRatesError:
            continue
    raise MissingFxRatesError([{"from": from_currency, "to": to_currency}])
