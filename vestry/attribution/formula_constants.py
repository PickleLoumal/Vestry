"""Strict, replayable input contracts for attributed formula constants."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.attribution.contracts import CanonicalQuantity, QuantitySemanticKey

_ANALYSIS_HORIZON_KEYS = frozenset(
    {
        "value",
        "dimension",
        "provenance",
        "start_date",
        "end_date",
        "day_count",
        "month_count",
    }
)
_UNIT_CONVERSION_KEYS = frozenset(
    {"value", "dimension", "provenance", "conversion"}
)
_CALENDAR_CONVERSIONS = {
    "months_per_year": Decimal("12"),
    "months_per_quarter": Decimal("3"),
}


def _exact_decimal(value: Any, *, name: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"Formula input {name!r} must be numeric")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"Formula input {name!r} is not an exact decimal") from exc
    if not result.is_finite():
        raise ValueError(f"Formula input {name!r} must be finite")
    return result


def normalize_typed_formula_constant(
    name: str,
    raw: dict[str, Any],
) -> tuple[dict[str, Any], CanonicalQuantity]:
    """Validate and recompute a semantic constant from its provenance fields."""

    provenance = str(raw.get("provenance") or "").strip().lower()
    dimension = str(raw.get("dimension") or "").strip().lower()
    supplied = _exact_decimal(raw.get("value"), name=name)

    if provenance == "analysis_horizon":
        unknown = set(raw) - _ANALYSIS_HORIZON_KEYS
        if unknown:
            raise ValueError(
                f"Formula input {name!r} has unsupported horizon fields: "
                f"{', '.join(sorted(unknown))}"
            )
        if dimension not in {"day", "month"}:
            raise ValueError(
                f"Formula input {name!r} analysis_horizon dimension must be "
                "day or month"
            )
        try:
            start = date.fromisoformat(str(raw.get("start_date") or ""))
            end = date.fromisoformat(str(raw.get("end_date") or ""))
        except ValueError as exc:
            raise ValueError(
                f"Formula input {name!r} requires ISO start_date and end_date"
            ) from exc
        if end < start:
            raise ValueError(f"Formula input {name!r} horizon is inverted")
        if dimension == "month":
            if "day_count" in raw:
                raise ValueError(
                    f"Formula input {name!r} month horizon cannot declare day_count"
                )
            if raw.get("month_count") != "complete_calendar_months":
                raise ValueError(
                    f"Formula input {name!r} month horizon requires "
                    "month_count=complete_calendar_months"
                )
            if start.day != 1 or end.day != monthrange(end.year, end.month)[1]:
                raise ValueError(
                    f"Formula input {name!r} month horizon must span complete "
                    "calendar months"
                )
            recomputed = Decimal(
                (end.year - start.year) * 12 + end.month - start.month + 1
            )
            if supplied != recomputed:
                raise ValueError(
                    f"Formula input {name!r} value differs from its analysis horizon"
                )
            normalized = {
                "value": format(supplied, "f"),
                "source": "constant",
                "unit": "month",
                "dimension": "month",
                "provenance": "analysis_horizon",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "month_count": "complete_calendar_months",
            }
            return normalized, CanonicalQuantity(
                decimal_value=supplied,
                dimension="duration",
                canonical_unit="month",
                semantic_role="formula_constant",
                temporal_scope=f"{start.isoformat()}/{end.isoformat()}",
                measure="analysis_horizon",
                semantic_key=QuantitySemanticKey(
                    metric_id="analysis_horizon",
                    period_id=f"{start.isoformat()}/{end.isoformat()}",
                    canonical_unit="month",
                ),
            )
        if "month_count" in raw:
            raise ValueError(
                f"Formula input {name!r} day horizon cannot declare month_count"
            )
        if "day_count" not in raw or not str(raw.get("day_count") or "").strip():
            raise ValueError(
                f"Formula input {name!r} requires an explicit day_count"
            )
        day_count = str(raw["day_count"]).strip().lower()
        if day_count not in {"inclusive", "exclusive_start"}:
            raise ValueError(
                f"Formula input {name!r} day_count must be inclusive or exclusive_start"
            )
        recomputed = Decimal(
            (end - start).days + (1 if day_count == "inclusive" else 0)
        )
        if supplied != recomputed:
            raise ValueError(
                f"Formula input {name!r} value differs from its analysis horizon"
            )
        normalized = {
            "value": format(supplied, "f"),
            "source": "constant",
            "unit": "day",
            "dimension": "day",
            "provenance": "analysis_horizon",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "day_count": day_count,
        }
        return normalized, CanonicalQuantity(
            decimal_value=supplied,
            dimension="duration",
            canonical_unit="day",
            semantic_role="formula_constant",
            temporal_scope=f"{start.isoformat()}/{end.isoformat()}",
            measure="analysis_horizon",
            semantic_key=QuantitySemanticKey(
                metric_id="analysis_horizon",
                period_id=f"{start.isoformat()}/{end.isoformat()}",
                canonical_unit="day",
            ),
        )

    if provenance == "unit_conversion":
        unknown = set(raw) - _UNIT_CONVERSION_KEYS
        if unknown:
            raise ValueError(
                f"Formula input {name!r} has unsupported conversion fields: "
                f"{', '.join(sorted(unknown))}"
            )
        conversion = str(raw.get("conversion") or "").strip().lower()
        if conversion == "ratio_to_percentage":
            dimension = dimension or "scalar"
            if dimension != "scalar":
                raise ValueError(
                    f"Formula input {name!r} ratio_to_percentage dimension "
                    "must be scalar"
                )
            if supplied != Decimal("100"):
                raise ValueError(
                    f"Formula input {name!r} ratio_to_percentage value must be 100"
                )
            normalized = {
                "value": "100",
                "source": "constant",
                "unit": "scalar",
                "dimension": "scalar",
                "provenance": "unit_conversion",
                "conversion": "ratio_to_percentage",
            }
            return normalized, CanonicalQuantity(
                decimal_value=Decimal("100"),
                dimension="scalar",
                canonical_unit="1",
                semantic_role="formula_constant",
                measure="ratio_to_percentage",
                semantic_key=QuantitySemanticKey(
                    metric_id="ratio_to_percentage",
                    canonical_unit="1",
                ),
            )
        if conversion in _CALENDAR_CONVERSIONS:
            expected = _CALENDAR_CONVERSIONS[conversion]
            dimension = dimension or "month"
            if dimension != "month":
                raise ValueError(
                    f"Formula input {name!r} {conversion} dimension must be month"
                )
            if supplied != expected:
                raise ValueError(
                    f"Formula input {name!r} {conversion} value must be {expected}"
                )
            normalized = {
                "value": format(expected, "f"),
                "source": "constant",
                "unit": "month",
                "dimension": "month",
                "provenance": "unit_conversion",
                "conversion": conversion,
            }
            return normalized, CanonicalQuantity(
                decimal_value=expected,
                dimension="duration",
                canonical_unit="month",
                semantic_role="formula_constant",
                measure="calendar_conversion",
                semantic_key=QuantitySemanticKey(
                    metric_id="calendar_conversion",
                    canonical_unit="month",
                ),
            )
        raise ValueError(
            f"Formula input {name!r} has unsupported unit conversion {conversion!r}"
        )

    raise ValueError(
        f"Formula input {name!r} requires evidence_ref or a supported "
        "typed provenance"
    )


__all__ = ["normalize_typed_formula_constant"]
