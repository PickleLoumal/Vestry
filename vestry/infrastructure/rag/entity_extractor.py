"""
Entity Extractor — Dual-Core aware entity extraction from pipeline results.

Key design principle: entities are extracted from pipeline DATA SOURCES,
not from conversation text. This ensures confidence scores reflect the
actual provenance of the data.

- QuantReport data → source_type="ledger", confidence=1.0
- IntelligencePayload market_data → source_type="market_data", confidence=0.7
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from vestry.infrastructure.rag.models import MemoryEntity
from vestry.logging import get_logger

logger = get_logger(__name__)


class EntityExtractor:
    """
    Extracts structured MemoryEntity objects from pipeline results.

    Respects the Dual-Core architecture:
    - Core A (deterministic): Quant ledger data → confidence=1.0
    - Core B (probabilistic): Scout market data → confidence=0.7
    """

    async def extract_from_pipeline_result(
        self,
        *,
        session_id: str,
        interaction_id: str,
        query: str,  # noqa: ARG002 — reserved for future text-based extraction
        quant_report: Any | None = None,
        scout_payload: dict[str, Any] | None = None,
    ) -> list[MemoryEntity]:
        """
        Extract entities from a completed pipeline result.

        Args:
            session_id: Current session identifier.
            interaction_id: Current interaction identifier.
            query: The user's original query (for tagging).
            quant_report: QuantReport or SpendingSimulationReport instance.
            scout_payload: Serialized IntelligencePayload dict.

        Returns:
            List of extracted MemoryEntity objects.
        """
        entities: list[MemoryEntity] = []

        if quant_report is not None:
            entities.extend(
                self._extract_from_quant(quant_report, session_id, interaction_id)
            )

        if scout_payload:
            entities.extend(
                self._extract_from_scout(scout_payload, session_id, interaction_id)
            )

        if entities:
            logger.info(
                "entities_extracted",
                count=len(entities),
                session_id=session_id,
                types=[e.entity_type for e in entities],
            )

        return entities

    def _extract_from_quant(
        self,
        report: Any,
        session_id: str,
        interaction_id: str,
    ) -> list[MemoryEntity]:
        """
        Extract deterministic entities from Quant reports.

        All numbers originate from the PostgreSQL ledger,
        so source_type="ledger" and confidence=1.0.
        """
        from vestry.agents.quant.models import QuantReport, SpendingSimulationReport

        entities: list[MemoryEntity] = []
        now = datetime.now(timezone.utc)

        def _make(
            name: str,
            value: str,
            numeric: float | None = None,
            *,
            tags: list[str] | None = None,
            meta: dict[str, Any] | None = None,
        ) -> MemoryEntity:
            return MemoryEntity(
                id=str(uuid.uuid4()),
                entity_name=name,
                entity_type="financial_metric",
                entity_value=value,
                entity_value_numeric=numeric,
                source_type="ledger",
                source_session_id=session_id,
                source_interaction_id=interaction_id,
                confidence=1.0,
                tags=tags or [],
                metadata=meta or {},
                first_seen_at=now,
                last_seen_at=now,
            )

        try:
            if isinstance(report, SpendingSimulationReport):
                sim = report.simulation
                if sim.liquid_assets_pre:
                    entities.append(
                        _make(
                            "liquid_assets",
                            f"HKD {sim.liquid_assets_pre:,.0f}",
                            sim.liquid_assets_pre,
                            tags=["simulation", "liquidity"],
                        )
                    )

            elif isinstance(report, QuantReport):
                metrics = report.metrics

                # Net worth
                if metrics.net_worth:
                    nw = metrics.net_worth
                    entities.append(
                        _make(
                            "net_worth",
                            f"HKD {nw.net_worth:,.0f}",
                            nw.net_worth,
                            tags=["balance_sheet"],
                            meta={
                                "total_assets": nw.total_assets,
                                "total_liabilities": nw.total_liabilities,
                            },
                        )
                    )
                    entities.append(
                        _make(
                            "total_assets",
                            f"HKD {nw.total_assets:,.0f}",
                            nw.total_assets,
                            tags=["balance_sheet"],
                        )
                    )
                    entities.append(
                        _make(
                            "total_liabilities",
                            f"HKD {nw.total_liabilities:,.0f}",
                            nw.total_liabilities,
                            tags=["balance_sheet"],
                        )
                    )

                # Burn rate
                if metrics.burn_rate:
                    burn = metrics.burn_rate
                    entities.append(
                        _make(
                            "burn_rate",
                            f"HKD {burn.mean:,.0f}/mo",
                            burn.mean,
                            tags=["cash_flow"],
                            meta={"median": burn.median, "volatility": burn.volatility},
                        )
                    )

                # Survival runway
                if metrics.survival_runway:
                    runway = metrics.survival_runway
                    entities.append(
                        _make(
                            "survival_runway",
                            f"{runway.months:.1f} months",
                            runway.months,
                            tags=["runway"],
                            meta={"status": runway.status},
                        )
                    )

                # Savings rate
                savings_rate_percent = metrics.savings_rate_percent
                if savings_rate_percent is not None:
                    entities.append(
                        _make(
                            "savings_rate_percent",
                            f"{savings_rate_percent:.1f}%",
                            savings_rate_percent,
                            tags=["cash_flow"],
                        )
                    )

                # Top expenses (first 5)
                if metrics.top_expenses:
                    for item in metrics.top_expenses[:5]:
                        entities.append(
                            MemoryEntity(
                                id=str(uuid.uuid4()),
                                entity_name=f"top_expense:{item.name}",
                                entity_type="financial_metric",
                                entity_value=f"{item.currency} {item.amount:,.2f}",
                                entity_value_numeric=item.amount,
                                source_type="ledger",
                                source_session_id=session_id,
                                source_interaction_id=interaction_id,
                                confidence=1.0,
                                tags=["expense", "category"],
                                metadata={
                                    "category_id": item.category_id,
                                    "root_category_id": item.root_category_id,
                                    "category_view": item.category_view,
                                },
                                first_seen_at=now,
                                last_seen_at=now,
                            )
                        )
        except Exception as e:
            logger.warning("quant_entity_extraction_failed", error=str(e))

        return entities

    def _extract_from_scout(
        self,
        payload: dict[str, Any],
        session_id: str,
        interaction_id: str,
    ) -> list[MemoryEntity]:
        """
        Extract market entities from Scout intelligence payload.

        Market data is probabilistic, so source_type="market_data"
        and confidence=0.7.
        """
        entities: list[MemoryEntity] = []
        now = datetime.now(timezone.utc)
        market_data = payload.get("market_data") or {}

        try:
            for ticker, data in market_data.items():
                if not isinstance(data, dict):
                    continue
                price = data.get("price") or data.get("current_price")
                if price is None:
                    continue

                currency = data.get("currency", "USD")
                numeric_price = (
                    float(price) if isinstance(price, (int, float)) else None
                )
                display = (
                    f"{currency} {price:,.2f}"
                    if isinstance(price, (int, float))
                    else str(price)
                )

                meta: dict[str, Any] = {"currency": currency}
                if data.get("change_percent") is not None:
                    meta["change_percent"] = data["change_percent"]
                if data.get("pe_ratio") is not None:
                    meta["pe_ratio"] = data["pe_ratio"]

                entities.append(
                    MemoryEntity(
                        id=str(uuid.uuid4()),
                        entity_name=ticker,
                        entity_type="market_data",
                        entity_value=display,
                        entity_value_numeric=numeric_price,
                        source_type="market_data",
                        source_session_id=session_id,
                        source_interaction_id=interaction_id,
                        confidence=0.7,
                        tags=["market", "price"],
                        metadata=meta,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )
        except Exception as e:
            logger.warning("scout_entity_extraction_failed", error=str(e))

        return entities
