"""Per-domain tool handler factories exposed through lazy Interfaces.

Each ``build_<domain>_handlers`` returns ``{tool_name: handler}`` for its
schema domain; the registry composes them into the full handler dict.  Keeping
the package boundary lazy prevents one domain's optional repository graph from
becoming an import-time dependency of every other domain.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORT_MODULES = {
    "build_budget_handlers": "vestry.orchestrator.tools.handlers.budget",
    "build_cashflow_handlers": "vestry.orchestrator.tools.handlers.cashflow",
    "build_goal_handlers": "vestry.orchestrator.tools.handlers.goals",
    "build_ledger_read_handlers": "vestry.orchestrator.tools.handlers.ledger_reads",
    "build_market_handlers": "vestry.orchestrator.tools.handlers.market",
    "build_skill_handler": "vestry.orchestrator.tools.handlers.misc",
    "build_quant_handlers": "vestry.orchestrator.tools.handlers.quant",
    "build_risk_handlers": "vestry.orchestrator.tools.handlers.risk",
    "build_scoring_handlers": "vestry.orchestrator.tools.handlers.scoring",
    "build_travel_handlers": "vestry.orchestrator.tools.handlers.travel",
    "build_valuation_handlers": "vestry.orchestrator.tools.handlers.valuation",
}

__all__ = list(_EXPORT_MODULES)


def __getattr__(name: str) -> Any:
    """Import only the domain Module that owns the requested factory."""

    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(name)
    return getattr(import_module(module_name), name)
