"""
Compatibility layer for legacy [[label:value:source]] `DataReference` citations.

**Single source of truth:** collect `FactRow` via `FactCollector` + family
extractors, then call `data_references_from_facts()` for `ResultChunk.references`.

`ReferenceCollector` is a legacy mutable helper (e.g. Quant agent hooks); prefer
the facts pipeline for new code.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from vestry.application.services.facts import FactCollector
from vestry.presentation.schemas.streaming import DataReference, FactRow

__all__ = [
    "ReferenceCollector",
    "FactCollector",
    "DataReference",
    "data_references_from_facts",
]


def data_references_from_facts(facts: Sequence[FactRow]) -> list[DataReference]:
    """
    Map structured facts to legacy `DataReference` rows (order and 1-based ids preserved).

    Does not re-parse tool payloads; use only after `FactCollector.get_facts()`.
    """
    out: list[DataReference] = []
    for i, fact in enumerate(facts, start=1):
        out.append(
            DataReference(
                id=i,
                source=fact.source,
                label=fact.label,
                value=fact.display_value,
                api_endpoint=fact.api_endpoint,
                query_timestamp=fact.query_timestamp,
                calculation_method=fact.calculation_method,
                raw_fields=fact.raw_fields,
                url=fact.url,
                confidence=fact.confidence,
            )
        )
    return out


class ReferenceCollector:
    """
    Collects data references during pipeline execution for provenance tracking.
    
    Thread-safe for single pipeline execution. Each pipeline should create
    its own ReferenceCollector instance.
    """

    def __init__(self) -> None:
        self._references: list[DataReference] = []
        self._counter = 0

    def add_quant(
        self,
        label: str,
        value: str,
        api_endpoint: str | None = None,
        raw_fields: list[str] | None = None,
    ) -> DataReference:
        """
        Register a Quant data source reference.
        
        Use for data fetched from ledger SQL.
        
        Args:
            label: Human-readable label (e.g., "Net Worth", "Liquid Assets")
            value: Formatted value string (e.g., "HKD 3.48M")
            api_endpoint: API endpoint or query (e.g., "ledger_sql/get_net_worth")
            raw_fields: Raw database fields used (e.g., ["total_assets", "total_liabilities"])
        
        Returns:
            The created DataReference (for chaining or inspection)
        """
        self._counter += 1
        ref = DataReference(
            id=self._counter,
            source="quant",
            label=label,
            value=value,
            api_endpoint=api_endpoint,
            raw_fields=raw_fields,
            query_timestamp=datetime.now().isoformat(),
        )
        self._references.append(ref)
        return ref

    def add_calc(
        self,
        label: str,
        value: str,
        calculation_method: str,
        confidence: float = 1.0,
    ) -> DataReference:
        """
        Register a calculated value reference.
        
        Use for derived/computed values from financial engines.
        
        Args:
            label: Human-readable label (e.g., "Runway", "Opportunity Cost")
            value: Formatted value string (e.g., "6.2 months", "HKD 1.2M")
            calculation_method: Description of calculation (e.g., "Cashflow DAG projection")
            confidence: Confidence score 0-1 (default 1.0 for deterministic calculations)
        
        Returns:
            The created DataReference (for chaining or inspection)
        """
        self._counter += 1
        ref = DataReference(
            id=self._counter,
            source="calc",
            label=label,
            value=value,
            calculation_method=calculation_method,
            confidence=confidence,
            query_timestamp=datetime.now().isoformat(),
        )
        self._references.append(ref)
        return ref

    def add_scout(
        self,
        label: str,
        value: str,
        url: str,
    ) -> DataReference:
        """
        Register a Scout/market data reference.
        
        Use for external data fetched from market APIs or web sources.
        
        Args:
            label: Human-readable label (e.g., "AAPL Price", "S&P 500")
            value: Formatted value string (e.g., "USD 182.52")
            url: Source URL where data was fetched
        
        Returns:
            The created DataReference (for chaining or inspection)
        """
        self._counter += 1
        ref = DataReference(
            id=self._counter,
            source="scout",
            label=label,
            value=value,
            url=url,
            query_timestamp=datetime.now().isoformat(),
        )
        self._references.append(ref)
        return ref

    def get_references(self) -> list[DataReference]:
        """
        Return all collected references.
        
        Returns a copy to prevent mutation of internal state.
        
        Returns:
            List of DataReference objects in registration order
        """
        return self._references.copy()

    def clear(self) -> None:
        """Clear all collected references and reset counter."""
        self._references.clear()
        self._counter = 0

    @property
    def count(self) -> int:
        """Return number of references collected."""
        return len(self._references)

    def __len__(self) -> int:
        """Support len() for convenience."""
        return len(self._references)

    def __repr__(self) -> str:
        return f"<ReferenceCollector refs={len(self._references)}>"
