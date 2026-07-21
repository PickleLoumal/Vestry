"""Immutable scope shared by every query in one financial analysis."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum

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

    window: CashFlowWindow
    reporting_currency: str
    timezone: str
    category_view: CategoryView = CategoryView.ROOT
    exclude_from_ei: bool = True

    @classmethod
    def create(
        cls,
        *,
        window: CashFlowWindow,
        reporting_currency: str,
        category_view: CategoryView | str = CategoryView.ROOT,
        timezone: str | None = None,
        exclude_from_ei: bool = True,
    ) -> FinancialAnalysisScope:
        return cls(
            window=window,
            reporting_currency=normalize_currency_code(reporting_currency),
            timezone=normalize_timezone_name(timezone or get_actor_timezone()),
            category_view=CategoryView(category_view),
            exclude_from_ei=bool(exclude_from_ei),
        )

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(
            self.metadata(include_fingerprint=False),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def metadata(self, *, include_fingerprint: bool = True) -> dict[str, object]:
        metadata: dict[str, object] = {
            "window": self.window.metadata(),
            "reporting_currency": self.reporting_currency,
            "timezone": self.timezone,
            "category_view": self.category_view.value,
            "exclude_from_ei": self.exclude_from_ei,
        }
        if include_fingerprint:
            metadata["scope_fingerprint"] = self.fingerprint
        return metadata
