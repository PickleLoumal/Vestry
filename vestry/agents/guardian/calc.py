"""
Backward-compat re-export. Computation now lives in quant domain.
"""

from vestry.agents.quant.calc import FormulaError, safe_eval

__all__ = ["FormulaError", "safe_eval"]
