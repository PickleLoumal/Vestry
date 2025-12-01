"""
StrategistAgent: aggregates outputs from Scout, Guardian, Quant into a user-facing recommendation stub.
"""
from __future__ import annotations

from typing import Any, Dict, List


class StrategistAgent:
    def synthesize(self, scout: Dict[str, Any], quant: Dict[str, Any], issues: List[str]) -> Dict[str, Any]:
        """Return a synthesized recommendation payload."""
        status = "ok" if not issues else "needs_review"
        advice = "Overall spending is within range; monitor discretionary items." if not issues else "Resolve issues before acting."
        return {
            "status": status,
            "advice": advice,
            "scout": scout,
            "quant": quant,
            "issues": issues,
        }
