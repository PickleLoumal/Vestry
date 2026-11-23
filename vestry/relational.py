"""Ibis expressions shared by database and captured-relation execution."""

from dataclasses import dataclass
from decimal import Decimal

import ibis
from ibis.common.annotations import SignatureValidationError
from ibis.expr import operations as ops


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
        column = fields[predicate.field]
        value = predicate.value
        if predicate.op not in {"is_null", "contains"} and value is not None:

            def literal(value, column=column):
                # Comparison must retain the operand's precision, not round it
                # to the stored column's scale before comparing.
                if column.type().is_numeric() and value is not None:
                    return ibis.literal(Decimal(str(value)))
                return ibis.literal(value, type=column.type())

            value = (
                [literal(v) for v in value] if predicate.op == "in" else literal(value)
            )
        match predicate.op:
            case "is_null":
                expression = column.isnull()
            case "eq":
                expression = column.isnull() if value is None else column == value
            case "ne":
                expression = column.notnull() if value is None else column != value
            case "lt":
                expression = column < value
            case "le":
                expression = column <= value
            case "gt":
                expression = column > value
            case "ge":
                expression = column >= value
            case "in":
                expression = column.isin(value)
            case "contains":
                try:
                    expression = ops.StringContains(
                        unicode_lower(column), unicode_lower(ibis.literal(value))
                    ).to_expr()
                except SignatureValidationError as exc:
                    raise ValueError(
                        f"contains requires text operands; {predicate.field!r} "
                        f"has type {column.type()}. Filter a text column instead."
                    ) from exc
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

    predicates: tuple
    fields: dict
    limit: int | None = None
    limit_keys: tuple[str, ...] = ()

    def scope(self):
        return [predicate.model_dump(mode="json") for predicate in self.predicates]

    def project(self, statement):
        from vestry.postgres_relations import PostgresRelations

        relations = PostgresRelations()
        table = relations.bind("vql_source", statement)
        selected = filter_relation(
            table,
            self.predicates,
            {f: self.fields[f](table) for p in self.predicates for f in p.fields},
        )
        if self.limit is not None:
            # Select identical members for both valuation and the posted rows.
            selected = selected.order_by(*self.limit_keys).limit(self.limit)
        return relations.statement(selected)

    def apply(self, statement, model):
        import sqlglot
        from sqlalchemy import select

        from vestry.postgres_relations import PostgresRelations

        relations = PostgresRelations()
        table = relations.bind("vql_source", statement)
        fields = {f: self.fields[f](table) for p in self.predicates for f in p.fields}
        expression = filter_relation(table, self.predicates, fields)
        query = relations.compile(expression)
        # This operation selects source rows. Preserve native JSON/UUID fields;
        # Ibis's client-result casts are unnecessary for SQLAlchemy hydration.
        query = query.select(sqlglot.exp.Star(), append=False)
        return select(model).from_statement(relations._statement(query))
