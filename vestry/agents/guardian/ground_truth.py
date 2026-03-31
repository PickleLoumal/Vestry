"""Build a deterministic fact registry directly from `FactRow` payloads."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from vestry.agents.guardian.verification import GroundTruthEntry
from vestry.presentation.schemas.streaming import FactRow


def build_registry(facts: Iterable[Mapping[str, Any] | FactRow]) -> list[GroundTruthEntry]:
    entries: list[GroundTruthEntry] = []
    for raw_fact in facts:
        row = raw_fact if isinstance(raw_fact, FactRow) else FactRow.model_validate(raw_fact)
        entries.append(
            GroundTruthEntry(
                fact_id=row.id,
                label=row.label,
                numeric_value=row.numeric_value,
                display_value=row.display_value,
                source=row.source,
                unit=row.unit,
            )
        )
    return entries
