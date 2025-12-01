"""
ScoutAgent: fetch or mock market/news intelligence.

Phase 3 minimal implementation returns mock data; real integration can plug in
Tavily/OpenBB/etc. later.
"""
from __future__ import annotations

from typing import Any, Dict, List


class ScoutAgent:
    def gather(self, portfolio: List[str] | None = None) -> Dict[str, Any]:
        """Return mock intelligence payload."""
        return {
            "source": "scout:mock",
            "portfolio": portfolio or [],
            "news": [
                {"headline": "Macro steady, mild inflation drift", "sentiment": "neutral"},
                {"headline": "Tech earnings inline with expectations", "sentiment": "neutral"},
            ],
            "prices": {"USDHKD": 7.8, "USDCNY": 7.1},
        }
