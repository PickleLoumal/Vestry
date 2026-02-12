"""
Tool aggregation for orchestrator runtime.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from langchain_core.tools import BaseTool

from vestry.agents.quant.tools import create_quant_tools
from vestry.agents.scout.tools import create_scout_tools

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent
    from vestry.agents.scout import ScoutAgent


def create_all_tools(
    quant_agent: "QuantAgent",
    scout_agent: "ScoutAgent",
) -> list[BaseTool]:
    """Aggregate all quant and scout tools for LLM tool calling."""
    return create_quant_tools(quant_agent) + create_scout_tools(scout_agent)
