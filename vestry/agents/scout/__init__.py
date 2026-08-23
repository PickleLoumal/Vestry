"""Scout market and macro data agent.

Web search belongs to the Vestry Loop and is intentionally not
part of Scout.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agent import ScoutAgent


def __getattr__(name: str) -> Any:
    if name == "ScoutAgent":
        from .agent import ScoutAgent

        return ScoutAgent
    raise AttributeError(name)


__all__ = ["ScoutAgent"]
