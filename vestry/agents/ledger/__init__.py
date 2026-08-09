"""Ledger agent package with a lazy proposal-tool boundary."""

from __future__ import annotations

from typing import Any

__all__ = [
    "create_default_proposal_service",
    "create_ledger_proposal_tools",
    "proposal_runtime_context",
]


def __getattr__(name: str) -> Any:
    """Load the large tool graph only when a runtime caller requests it."""

    if name not in __all__:
        raise AttributeError(name)
    from vestry.agents.ledger import tools

    return getattr(tools, name)
