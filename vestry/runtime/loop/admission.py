"""Deterministic turn admission; the active agent selects runtime skills."""

from __future__ import annotations

import re
from dataclasses import dataclass

from vestry.config import get_settings
from vestry.runtime.loop.models import TurnExecutionKind, TurnRequest, TurnRoute

_DIRECT_PHRASE_PATTERN = (
    r"(?:hi|hello|hey|hiya|yo|good\s+(?:morning|afternoon|evening)|"
    r"thanks?|thank\s+you|thx|bye|goodbye|see\s+you|你好|您好|嗨|哈[啰囉喽]|"
    r"谢谢|多谢|再见|晚安)"
)
_DIRECT_SEPARATOR_PATTERN = r"[\s!\uFF01,.\uFF0C。?\uFF1F~\uFF5E]+"
_DIRECT_GREETING_RE = re.compile(
    rf"^{_DIRECT_PHRASE_PATTERN}"
    rf"(?:{_DIRECT_SEPARATOR_PATTERN}{_DIRECT_PHRASE_PATTERN})*"
    rf"[\s!\uFF01,.\uFF0C。?\uFF1F~\uFF5E]*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TurnPlan:
    route: TurnRoute
    execution_kind: TurnExecutionKind = TurnExecutionKind.CHAT


def plan_turn(request: TurnRequest) -> TurnPlan:
    missions_enabled = get_settings().financial_missions_enabled
    raw_kind = request.metadata.get("turn_execution_kind")
    if isinstance(raw_kind, str):
        kind = TurnExecutionKind(raw_kind)
        if kind is TurnExecutionKind.FINANCIAL_MISSION and not missions_enabled:
            kind = TurnExecutionKind.CHAT
        return TurnPlan(route=TurnRoute.AGENTIC, execution_kind=kind)
    if (
        missions_enabled
        and request.metadata.get("financial_mission_mode") == "required"
    ):
        return TurnPlan(
            route=TurnRoute.AGENTIC,
            execution_kind=TurnExecutionKind.FINANCIAL_MISSION,
        )
    normalized = " ".join(request.query.strip().split())
    direct = bool(
        normalized
        and len(normalized) <= 48
        and _DIRECT_GREETING_RE.fullmatch(normalized)
    )
    return TurnPlan(route=TurnRoute.DIRECT if direct else TurnRoute.AGENTIC)
