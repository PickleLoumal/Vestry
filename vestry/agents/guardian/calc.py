"""
Backward-compat re-export. Computation now lives in quant MCP.
"""

from vestry.mcp_servers.quant.calc import FormulaError, safe_eval

__all__ = ["FormulaError", "safe_eval"]
