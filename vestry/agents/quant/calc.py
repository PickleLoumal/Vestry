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
import operator
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class FormulaError(ValueError):
    """Raised when a formula is invalid or uses disallowed constructs."""


def safe_eval(formula: str, context: dict[str, Decimal]) -> Decimal:
    """
    Safely evaluate an arithmetic formula with variable substitution.

    Args:
        formula: A string like "other_debt / net_worth * 100"
        context: Variable name -> exact Decimal value mapping

    Returns:
        The exact Decimal result under decimal-expression-v1 semantics.

    Raises:
        FormulaError: If the formula uses disallowed constructs or
                      references undefined variables.
    """
    if not formula or not formula.strip():
        raise FormulaError("Empty formula")

    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Syntax error in formula: {exc}") from exc

    try:
        with localcontext() as decimal_context:
            decimal_context.prec = 28
            decimal_context.rounding = ROUND_HALF_EVEN
            result = _eval_node(tree.body, context)
    except (InvalidOperation, ZeroDivisionError) as exc:
        raise FormulaError(f"Invalid decimal operation: {exc}") from exc

    if not result.is_finite():
        raise FormulaError(f"Formula produced non-finite result: {result}")

    return result


def formula_variable_names(formula: str) -> tuple[str, ...]:
    """Return referenced variable names in first-use order."""

    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Syntax error in formula: {exc}") from exc
    names: dict[str, None] = {}

    class _FirstUseVisitor(ast.NodeVisitor):
        def visit_Name(self, node: ast.Name) -> None:
            names.setdefault(node.id, None)

    _FirstUseVisitor().visit(tree)
    return tuple(names)


def formula_numeric_literals(formula: str) -> tuple[Decimal, ...]:
    """Return exact numeric literals used by an expression.

    Quant formulas may retain the arithmetic identities 0 and 1 inline. Every
    other semantic number must arrive as a named, attributable input.
    """

    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Syntax error in formula: {exc}") from exc
    return tuple(
        Decimal(str(node.value))
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and type(node.value) in {int, float}
    )


def positional_formula(formula: str, names: tuple[str, ...]) -> str:
    """Rewrite named variables to the Guardian's x0/x1 positional contract."""

    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Syntax error in formula: {exc}") from exc
    positions = {name: index for index, name in enumerate(names)}

    class _Rewriter(ast.NodeTransformer):
        def visit_Name(self, node: ast.Name) -> ast.Name:
            if node.id not in positions:
                raise FormulaError(
                    f"Formula variable {node.id!r} has no input position"
                )
            return ast.copy_location(
                ast.Name(id=f"x{positions[node.id]}", ctx=ast.Load()),
                node,
            )

    rewritten = _Rewriter().visit(tree)
    ast.fix_missing_locations(rewritten)
    return ast.unparse(rewritten.body)


def _eval_node(node: ast.AST, ctx: dict[str, Decimal]) -> Decimal:
    """Recursively evaluate an AST node against the context."""

    # Numeric literal: 42, 3.14
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return Decimal(str(node.value))
        raise FormulaError(f"Non-numeric constant: {node.value!r}")

    # Variable reference: net_worth, other_debt
    if isinstance(node, ast.Name):
        name = node.id
        if name not in ctx:
            raise FormulaError(
                f"Undefined variable '{name}'. Available: {sorted(ctx.keys())}"
            )
        value = ctx[name]
        if not isinstance(value, Decimal) or not value.is_finite():
            raise FormulaError(f"Variable {name!r} is not a finite Decimal")
        return value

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
