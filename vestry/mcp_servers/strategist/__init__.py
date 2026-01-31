"""
Strategist MCP server module.
"""

from vestry.mcp_servers.strategist.server import StrategistMcpServer
from vestry.mcp_servers.strategist.tools import STRATEGIST_TOOL_SPECS

__all__ = [
    "StrategistMcpServer",
    "STRATEGIST_TOOL_SPECS",
]
