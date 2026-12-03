"""Ibis expressions shared by database and captured-relation execution."""

from dataclasses import dataclass
from decimal import Decimal

import ibis
from ibis.expr import operations as ops

from vestry.predicates import COMPARISONS, finite_decimal


@ibis.udf.scalar.builtin(name="vestry_text_lower", database="public")
def unicode_lower(value: str) -> str:
    """Database-owned Unicode classification for VQL text predicates."""


def filter_relation(table, predicates, fields):
    def compile_predicate(predicate):
        if predicate.op in {"and", "or"}:
            combine = ibis.and_ if predicate.op == "and" else ibis.or_
            expression = (
                ibis.literal(combine())
                if not predicate.predicates
                else combine(*(compile_predicate(p) for p in predicate.predicates))
            )
            return ~expression if predicate.negate else expression
        column = table[fields[predicate.field]]
        dtype = column.type()
        value = predicate.value

        def literal(item):
            # Preserve operand precision when lowering a numeric column. Direct
            # relational callers can supply a wire literal without a VQL plan.
            if dtype.is_numeric() and item is not None:
                return ibis.literal(
                    item if isinstance(item, Decimal) else finite_decimal(item)
                )
            return ibis.literal(item, type=dtype)

        if predicate.op == "is_null" or (value is None and predicate.op == "eq"):
            expression = column.isnull()
        elif value is None and predicate.op == "ne":
            expression = column.notnull()
        elif predicate.op == "in":
            expression = column.isin([literal(item) for item in value])
        elif predicate.op == "contains":
            if not dtype.is_string():
                raise ValueError(
                    f"contains requires text operands for {predicate.field!r}"
                )
            expression = ops.StringContains(
                unicode_lower(column), unicode_lower(ibis.literal(value))
            ).to_expr()
        else:
            expression = COMPARISONS[predicate.op](column, literal(value))
        return ~expression if predicate.negate else expression

    expressions = [compile_predicate(p) for p in predicates]
    return table.filter(expressions) if expressions else table


@dataclass(frozen=True)
class DatabaseSelection:
    """An immutable relational selection, compiled inside the owning DB read.

    The domain owns field bindings and the base SQLAlchemy statement, including
    ledger scoping. Ibis compiles operators; SQLGlot composes the CTE. Neither
    step opens a second connection or copies source rows into an in-memory DB.
    """

    source_name: str
    predicates: tuple
    column_paths: dict
    model_columns: dict
    limit: int | None = None
    limit_keys: tuple[str, ...] = ()

    def scope(self):
        return [predicate.model_dump(mode="json") for predicate in self.predicates]

    @property
    def predicate_fields(self):
        return sorted(
            {name for predicate in self.predicates for name in predicate.fields}
        )

    def filter(self, table, paths):
        bound = {}
        for field in self.predicate_fields:
            column = paths.get(field, field)
            if column not in table.schema():
                raise SourceBindingError(self.source_name, field, column)
            bound[field] = column
        return filter_relation(table, self.predicates, bound)

    def select(self, table):
        selected = self.filter(table, self.column_paths)
        if self.limit is not None:
            selected = selected.order_by(*self.limit_keys).limit(self.limit)
        return selected

    def project(self, statement):
        from vestry.postgres_relations import PostgresRelations

        relations = PostgresRelations()
        return relations.statement(self.select(relations.bind("vql_source", statement)))

    def apply(self, statement, model):
        from sqlalchemy import select
        from sqlglot import exp

        from vestry.postgres_relations import PostgresRelations

        # Keep the original columns for ORM hydration. Predicate inputs may be
        # computed (upper-case currency) or cast (UUID identity).
        paths = {
            field: f"vql_filter_{i}" for i, field in enumerate(self.predicate_fields)
        }
        inputs = [
            self.model_columns[field].label(label) for field, label in paths.items()
        ]
        relations = PostgresRelations()
        selected = self.filter(
            relations.bind("vql_source", statement.add_columns(*inputs)), paths
        )
        query = relations.compile(selected).select(
            *(exp.column(col.key, quoted=True) for col in statement.selected_columns),
            append=False,
        )
        return select(model).from_statement(relations._statement(query))


class SourceBindingError(RuntimeError):
    def __init__(self, source, field, column):
        self.details = {"phase": "source_binding", "source": source, "field": field}
        super().__init__(
            f"{source}: cannot bind filter field {field!r} to source column {column!r}"
        )
