"""
Reference Collector Service.

Collects data references during pipeline execution for provenance tracking.
Backend tracks data sources; frontend matches citations by (label, value, source) tuple.

Usage:
    collector = ReferenceCollector()
    
    # When fetching data from Quant
    collector.add_quant(
        label="Net Worth",
        value="HKD 3.48M",
        api_endpoint="firefly_sql/get_net_worth",
        raw_fields=["total_assets", "total_liabilities"],
    )
    
    # When computing derived values
    collector.add_calc(
        label="Runway",
        value="6.2 months",
        calculation_method="Cashflow DAG projection with inflation",
    )
    
    # When fetching market data
    collector.add_scout(
        label="AAPL Price",
        value="USD 182.52",
        url="https://finance.yahoo.com/quote/AAPL",
    )
    
    # Get all references for ResultChunk
    references = collector.get_references()
"""

from __future__ import annotations

from datetime import datetime

from vestry.presentation.schemas.streaming import DataReference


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
        
        Use for data fetched from Firefly SQL or Beancount ledger.
        
        Args:
            label: Human-readable label (e.g., "Net Worth", "Liquid Assets")
            value: Formatted value string (e.g., "HKD 3.48M")
            api_endpoint: API endpoint or query (e.g., "firefly_sql/get_net_worth")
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
