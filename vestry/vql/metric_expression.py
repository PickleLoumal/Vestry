"""Bind named scalars and relation fields into one expression dependency graph."""

import ast
import io
import keyword
import tokenize
import unicodedata
from dataclasses import dataclass

from pydantic import BaseModel

from vestry.financial_formulas import PERIODIC_FORMULAS
from vestry.quantities.formula_semantics import (
    QUANTITY_SCALE_CONVERSIONS,
    round_places,
)
from vestry.vql import VQL_DECIMAL_PRECISION


class ColumnExpression(BaseModel):
    """Bound row arithmetic shared by public projections and reductions."""

    name: str
    expression: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Operand:
    source: str
    field: str


@dataclass(frozen=True)
class RelationCall:
    """A composable operation lowered to the existing relational operators."""

    operation: str
    argument: "MetricExpression"
    per_unit: str | None = None
    currency: str | None = None
    rates: str | None = None

    @property
    def key(self):
        return (
            self.operation,
            self.argument.key,
            self.per_unit,
            self.currency,
            self.rates,
        )


@dataclass(frozen=True)
class MetricExpression:
    expression: str
    operands: dict[str, Operand | RelationCall]
    has_quantity_literal: bool = False

    @property
    def references(self):
        return tuple(
            reference
            for operand in self.operands.values()
            for reference in (
                operand.argument.references
                if isinstance(operand, RelationCall)
                else (operand,)
            )
        )

    @property
    def rate_relations(self):
        return tuple(
            relation
            for operand in self.operands.values()
            if isinstance(operand, RelationCall)
            for relation in (
                *operand.argument.rate_relations,
                *((operand.rates,) if operand.rates is not None else ()),
            )
        )

    @property
    def key(self):
        return (
            self.expression,
            tuple(
                o.key if isinstance(o, RelationCall) else o
                for o in self.operands.values()
            ),
        )


def bind_expression(expression: str, *, source: str | None = None) -> MetricExpression:
    """Bind the public identifier vocabulary before parsing arithmetic syntax."""
    expression = expression.strip()
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(expression).readline))
        names = {token.string for token in tokens if token.type == tokenize.NAME}
        encoded = {}
        for name in sorted(names):
            # Python normalizes names during AST parsing; VQL keeps exact identities.
            if keyword.iskeyword(name) or unicodedata.normalize("NFKC", name) != name:
                alias = f"__vql_identifier_{len(encoded)}"
                while alias in names:
                    alias += "_"
                encoded[name] = alias
        if encoded:
            expression = tokenize.untokenize(
                (token.type, encoded.get(token.string, token.string))
                if token.type == tokenize.NAME
                else (token.type, token.string)
                for token in tokens
            )
        return _bind_expression(
            expression,
            source=source,
            identifiers={alias: name for name, alias in encoded.items()},
        )
    except (tokenize.TokenError, SyntaxError) as exc:
        raise ValueError(
            "VQL requires a valid arithmetic expression. Filter rows with "
            "View.where, then reduce the filtered relation, for example "
            "sum(filtered.amount); SQL WHERE clauses are not arithmetic."
        ) from exc


def _bind_expression(expression, *, source, identifiers) -> MetricExpression:
    tree = ast.parse(expression, mode="eval")
    operands = {}
    replacements = []
    raw = expression.encode()
    offsets = [0]
    for line in raw.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))

    class References(ast.NodeVisitor):
        def replace(self, node, name, operand):
            if name not in operands:
                operands[name] = operand
            replacements.append(
                (
                    offsets[node.lineno - 1] + node.col_offset,
                    offsets[node.end_lineno - 1] + node.end_col_offset,
                    f"x{list(operands).index(name)}".encode(),
                )
            )

        def reference(self, node):
            parts = []
            root = node
            while isinstance(root, ast.Attribute):
                parts.append(identifiers.get(root.attr, root.attr))
                root = root.value
            if not isinstance(root, ast.Name):
                raise ValueError("Metric fields use relation.field coordinates")
            root_name = identifiers.get(root.id, root.id)
            name = ".".join([root_name, *reversed(parts)])
            self.replace(
                node,
                name,
                Operand(
                    root_name if source is None else source,
                    ".".join(reversed(parts)) if source is None else name,
                ),
            )

        def visit_Attribute(self, node):
            self.reference(node)

        def visit_Call(self, node):
            functions = {
                "min",
                "max",
                "abs",
                "round",
                "ln",
                "exp",
                "period_equivalent",
                "convert_currency",
                "quantity",
            }
            functions.update(QUANTITY_SCALE_CONVERSIONS)
            functions.update(PERIODIC_FORMULAS)
            if source is None:
                functions.update({"sum", "mean", "median", "count"})
            if not isinstance(node.func, ast.Name) or node.func.id not in functions:
                raise ValueError(
                    "Expression functions are " + ", ".join(sorted(functions))
                )
            if node.func.id == "round":
                round_places(node, precision=VQL_DECIMAL_PRECISION)
            if node.keywords:
                raise ValueError("Metric functions use positional arguments")
            if node.func.id == "quantity":
                # Literal syntax and units belong to the canonical algebra.
                # They introduce no relation references or source conversions.
                return
            if node.func.id == "period_equivalent":
                if (
                    len(node.args) != 2
                    or not isinstance(node.args[1], ast.Constant)
                    or not isinstance(node.args[1].value, str)
                ):
                    raise ValueError(
                        "period_equivalent(value, period) requires a calendar or "
                        "fixed-day period name"
                    )
                self.replace(
                    node,
                    ast.get_source_segment(expression, node),
                    RelationCall(
                        "period_equivalent",
                        _bind_expression(
                            ast.get_source_segment(expression, node.args[0]),
                            source=source,
                            identifiers=identifiers,
                        ),
                        node.args[1].value,
                    ),
                )
                return
            if node.func.id == "convert_currency":
                if (
                    len(node.args) != 3
                    or not isinstance(node.args[1], ast.Constant)
                    or not isinstance(node.args[1].value, str)
                    or not isinstance(node.args[2], ast.Name)
                ):
                    raise ValueError(
                        "convert_currency(value, currency, rates) requires a "
                        "currency code and a named financial.fx relation"
                    )
                self.replace(
                    node,
                    ast.get_source_segment(expression, node),
                    RelationCall(
                        "convert_currency",
                        _bind_expression(
                            ast.get_source_segment(expression, node.args[0]),
                            source=source,
                            identifiers=identifiers,
                        ),
                        currency=node.args[1].value,
                        rates=identifiers.get(node.args[2].id, node.args[2].id),
                    ),
                )
                return
            if (
                source is None
                and node.func.id in {"sum", "min", "max", "mean", "median", "count"}
                and len(node.args) == 1
            ):
                argument = node.args[0]
                bound = _bind_expression(
                    ast.get_source_segment(expression, argument),
                    source=None,
                    identifiers=identifiers,
                )
                sources = {operand.source for operand in bound.references}

                def has_reduction(value):
                    return any(
                        isinstance(o, RelationCall)
                        and (
                            o.operation not in {"period_equivalent", "convert_currency"}
                            or has_reduction(o.argument)
                        )
                        for o in value.operands.values()
                    )

                if len(sources) != 1 or has_reduction(bound):
                    raise ValueError(
                        "A column reduction requires one relation; join or "
                        "aggregate its inputs into that relation first"
                    )
                self.replace(
                    node,
                    ast.get_source_segment(expression, node),
                    RelationCall(node.func.id, bound),
                )
                return
            for argument in node.args:
                self.visit(argument)

        def visit_Name(self, node):
            if source is None:
                name = identifiers.get(node.id, node.id)
                self.replace(node, f"{name}.value", Operand(name, "value"))
            else:
                self.reference(node)

    # Capture typed premises before nested expressions are lowered to SQL.
    has_quantity_literal = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "quantity"
        for node in ast.walk(tree)
    )
    References().visit(tree)
    if isinstance(tree.body, (ast.Name, ast.Attribute)):
        # Parentheses and spelling do not turn a field projection into arithmetic.
        return MetricExpression("x0", operands)
    for start, end, replacement in sorted(replacements, reverse=True):
        raw = raw[:start] + replacement + raw[end:]
    return MetricExpression(raw.decode(), operands, has_quantity_literal)
