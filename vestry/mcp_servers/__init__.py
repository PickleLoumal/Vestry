"""
MCP server registry.
"""

from vestry.mcp_servers.quant.server import QuantMcpServer
from vestry.mcp_servers.scout.server import ScoutMcpServer

__all__ = [
    "QuantMcpServer",
    "ScoutMcpServer",
]
