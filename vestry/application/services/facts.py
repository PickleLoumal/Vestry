"""
Per-request structured fact collection (`FactRow`).

Assigns opaque `fact_0001`-style ids, monotonic `display_order`, and timestamps.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from vestry.presentation.schemas.streaming import FactRow


def _utc_iso_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class FactCollector:
    """Accumulates `FactRow` instances for one pipeline / request."""

    def __init__(
        self,
        *,
        id_prefix: str = "fact",
        pad_width: int = 4,
    ) -> None:
        self._facts: list[FactRow] = []
        self._seq = 0
        self._id_prefix = id_prefix
        self._pad_width = pad_width
        self._by_key: dict[tuple, FactRow] = {}

    def add(
        self,
        *,
        source: Literal["quant", "calc", "scout"],
        kind: Literal["metric", "price", "ratio", "cashflow", "simulation", "derived"],
        label: str,
        display_value: str,
        fact_scope: Literal["user_financial", "external_market", "derived"],
        numeric_value: float | None = None,
        unit: str | None = None,
        currency: str | None = None,
        query_timestamp: str | None = None,
        tool_name: str | None = None,
        api_endpoint: str | None = None,
        field_path: str | None = None,
        raw_fields: list[str] | None = None,
        url: str | None = None,
        calculation_method: str | None = None,
        confidence: float | None = None,
        group: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> FactRow:
        if numeric_value is not None:
            key: tuple = (label, numeric_value, unit, currency)
        else:
            key = (label, display_value)
        existing = self._by_key.get(key)
        if existing is not None:
            return existing
        self._seq += 1
        fact_id = f"{self._id_prefix}_{self._seq:0{self._pad_width}d}"
        row = FactRow(
            id=fact_id,
            source=source,
            kind=kind,
            label=label,
            numeric_value=numeric_value,
            display_value=display_value,
            unit=unit,
            currency=currency,
            query_timestamp=query_timestamp or _utc_iso_timestamp(),
            tool_name=tool_name,
            api_endpoint=api_endpoint,
            field_path=field_path,
            raw_fields=raw_fields,
            url=url,
            calculation_method=calculation_method,
            confidence=confidence,
            fact_scope=fact_scope,
            group=group,
            metadata=metadata,
            display_order=self._seq,
        )
        self._facts.append(row)
        self._by_key[key] = row
        return row

    def get_facts(self) -> list[FactRow]:
        return list(self._facts)

    def advance_to(self, sequence: int) -> None:
        """Ensure future fact ids are greater than an already-issued sequence."""
        if sequence > self._seq:
            self._seq = sequence

    def clear(self) -> None:
        self._facts.clear()
        self._by_key.clear()
        self._seq = 0
