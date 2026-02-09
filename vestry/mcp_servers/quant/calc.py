"""
Safe Arithmetic Formula Evaluator.

Evaluates LLM-generated formulas against a variable context without
executing arbitrary code. Uses Python's `ast` module to parse formulas
into an AST, then walks only permitted node types.

Allowed:
- Arithmetic operators: +, -, *, /
- Unary operators: +, - (negation)
- Parentheses for grouping
- Float/int literals
- Variable names that exist in the provided context dict

Forbidden (raises ValueError):
- Function calls
- Attribute access
- Imports / exec / eval
- String operations
- Subscript / index access
- Anything not in the explicit allowlist
"""

from __future__ import annotations

import ast
import math
from typing import Any

_ALLOWED_BINOPS = {
    ast.Add: float.__add__,
    ast.Sub: float.__sub__,
    ast.Mult: float.__mul__,
    ast.Div: float.__truediv__,
}

_ALLOWED_UNARYOPS = {
    ast.UAdd: float.__pos__,
    ast.USub: float.__neg__,
}


class FormulaError(ValueError):
    """Raised when a formula is invalid or uses disallowed constructs."""


def safe_eval(formula: str, context: dict[str, float]) -> float:
    """
    Safely evaluate an arithmetic formula with variable substitution.

    Args:
        formula: A string like "other_debt / net_worth * 100"
        context: Variable name → float value mapping

    Returns:
        The computed float result.

    Raises:
        FormulaError: If the formula uses disallowed constructs or
                      references undefined variables.
    """
    if not formula or not formula.strip():
        raise FormulaError("Empty formula")

    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"Syntax error in formula: {e}") from e

    result = _eval_node(tree.body, context)

    if not math.isfinite(result):
        raise FormulaError(f"Formula produced non-finite result: {result}")

    return result


def _eval_node(node: ast.AST, ctx: dict[str, float]) -> float:
    """Recursively evaluate an AST node against the context."""

    # Numeric literal: 42, 3.14
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return float(node.value)
        raise FormulaError(f"Non-numeric constant: {node.value!r}")

    # Variable reference: net_worth, other_debt
    if isinstance(node, ast.Name):
        name = node.id
        if name not in ctx:
            raise FormulaError(
                f"Undefined variable '{name}'. Available: {sorted(ctx.keys())}"
            )
        return float(ctx[name])

    # Binary operation: a + b, x / y
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_BINOPS:
            raise FormulaError(f"Disallowed operator: {op_type.__name__}")
        left = _eval_node(node.left, ctx)
        right = _eval_node(node.right, ctx)
        op_fn = _ALLOWED_BINOPS[op_type]
        if op_type is ast.Div and right == 0:
            raise FormulaError("Division by zero")
        return op_fn(left, right)

    # Unary operation: -x, +x
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_UNARYOPS:
            raise FormulaError(f"Disallowed unary operator: {op_type.__name__}")
        operand = _eval_node(node.operand, ctx)
        return _ALLOWED_UNARYOPS[op_type](operand)

    # Everything else is forbidden
    raise FormulaError(
        f"Disallowed AST node: {type(node).__name__}. "
        "Only arithmetic expressions with +, -, *, / and variable references are allowed."
    )
