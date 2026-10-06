"""Immutable scope shared by every query in one financial analysis."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.business_date import get_actor_timezone, normalize_timezone_name
from vestry.ledger.cashflow_windows import CashFlowWindow
from vestry.ledger.currencies import normalize_currency_code


class CategoryView(StrEnum):
    """Supported category aggregation grains."""

    ROOT = "root"
    LEAF = "leaf"
    FULL_PATH = "full_path"


@dataclass(frozen=True, slots=True)
class FinancialAnalysisScope:
    """Canonical query assumptions for a single financial analysis."""

    ledger_id: str
    window: CashFlowWindow
    reporting_currency: str
    timezone: str
    category_view: CategoryView = CategoryView.ROOT
    respect_ei_exclusion: bool = True

    @classmethod
    def create(
        cls,
        *,
        ledger_id: str,
        window: CashFlowWindow,
        reporting_currency: str,
        category_view: CategoryView | str = CategoryView.ROOT,
        timezone: str | None = None,
        respect_ei_exclusion: bool = True,
    ) -> FinancialAnalysisScope:
        return cls(
            ledger_id=_required_ledger_id(ledger_id),
            window=window,
            reporting_currency=normalize_currency_code(reporting_currency),
            timezone=normalize_timezone_name(timezone or get_actor_timezone()),
            category_view=CategoryView(category_view),
            respect_ei_exclusion=bool(respect_ei_exclusion),
        )

    @property
    def fingerprint(self) -> str:
        return scope_fingerprint(
            self.metadata(include_fingerprint=False),

        )

    def metadata(self, *, include_fingerprint: bool = True) -> dict[str, object]:
        metadata: dict[str, object] = {
            "ledger_id": self.ledger_id,
            "entity_scope": f"ledger:{self.ledger_id}",
            "window": self.window.metadata(),
            "reporting_currency": self.reporting_currency,
            "timezone": self.timezone,
            "category_view": self.category_view.value,
            "respect_ei_exclusion": self.respect_ei_exclusion,
        }
        if include_fingerprint:
            metadata["scope_fingerprint"] = self.fingerprint
        return metadata


def _required_ledger_id(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("financial analysis scope requires ledger_id")
    return normalized
