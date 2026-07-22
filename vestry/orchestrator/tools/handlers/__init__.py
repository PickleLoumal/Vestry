"""Per-domain tool handler factories.

Each ``build_<domain>_handlers`` returns ``{tool_name: handler}`` for its
schema domain; the registry composes them into the full handler dict.
"""

from __future__ import annotations

from vestry.orchestrator.tools.handlers.budget import build_budget_handlers
from vestry.orchestrator.tools.handlers.cashflow import build_cashflow_handlers
from vestry.orchestrator.tools.handlers.ledger_reads import build_ledger_read_handlers
from vestry.orchestrator.tools.handlers.market import build_market_handlers
from vestry.orchestrator.tools.handlers.misc import build_skill_handler
from vestry.orchestrator.tools.handlers.quant import build_quant_handlers
from vestry.orchestrator.tools.handlers.risk import build_risk_handlers
from vestry.orchestrator.tools.handlers.scoring import build_scoring_handlers
from vestry.orchestrator.tools.handlers.travel import build_travel_handlers
from vestry.orchestrator.tools.handlers.valuation import build_valuation_handlers

__all__ = [
    "build_budget_handlers",
    "build_cashflow_handlers",
    "build_ledger_read_handlers",
    "build_market_handlers",
    "build_quant_handlers",
    "build_risk_handlers",
    "build_scoring_handlers",
    "build_skill_handler",
    "build_travel_handlers",
    "build_valuation_handlers",
]
