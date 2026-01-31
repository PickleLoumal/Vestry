"""
MCP server registry.
"""

from vestry.mcp_servers.quant.server import QuantMcpServer
from vestry.mcp_servers.scout.server import ScoutMcpServer
from vestry.mcp_servers.strategist.server import StrategistMcpServer

__all__ = [
    "QuantMcpServer",
    "ScoutMcpServer",
    "StrategistMcpServer",
]
