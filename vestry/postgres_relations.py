"""Compose Ibis expressions over source-owned PostgreSQL statements.

The statements retain tenancy, business dates and domain semantics. Ibis owns
relational compilation; PostgreSQL owns execution. No source rows are fetched
to register an intermediate table in another database.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import ibis
import sqlglot
from ibis.backends.sql.compilers.postgres import compiler
from ibis.backends.sql.datatypes import PostgresType
from ibis.expr import datatypes as dt
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import asyncpg
from sqlalchemy.sql.sqltypes import TupleType


@ibis.udf.scalar.builtin
def row_to_json(row) -> dt.JSON:
    """Bind PostgreSQL's composite-row serializer without a Python UDF."""


@dataclass
class PostgresRelations:
    sources: dict = field(default_factory=dict)
    parameters: dict = field(default_factory=dict)
    parameter_types: dict = field(default_factory=dict)

    def bind_values(self, name, columns):
        """Bind immutable external values as typed PostgreSQL array parameters.

        Source-owned SELECTs use bind(). Values here are already captured result
        coordinates, including derived/external facts, and must not reread a
        changing ledger. No temporary database, persisted copy or row SQL is made.
        """
        arguments = []
        for ordinal, (dtype, values) in enumerate(columns.values()):
            parameter = f"{name}_p{ordinal}"
            self.parameters[parameter] = values
            arguments.append(f"CAST(:{parameter} AS {PostgresType.to_string(dtype)}[])")
        names = ", ".join(
            sqlglot.exp.to_identifier(name, quoted=True).sql(dialect="postgres")
            for name in columns
        )
        projection = []
        for column, (dtype, _) in columns.items():
            identifier = sqlglot.exp.to_identifier(column, quoted=True).sql(
                dialect="postgres"
            )
            projection.append(
                f'{identifier} COLLATE "C" AS {identifier}'
                if dtype.is_string()
                else identifier
            )
        self.sources[name] = sqlglot.parse_one(
            f"SELECT {', '.join(projection)} "
            f"FROM UNNEST({', '.join(arguments)}) AS values_({names})",
            read="postgres",
        )
        return ibis.table(
            {key: dtype for key, (dtype, _) in columns.items()}, name=name
        )

    def bind(self, name, statement):
        """Bind a composable, typed SELECT without executing it."""
        dialect = asyncpg.dialect(paramstyle="named")
        relation = ibis.table(
            {
                column.key: PostgresType.from_string(
                    column.type.compile(dialect=dialect)
                )
                for column in statement.selected_columns
            },
            name=name,
        )
        compiled = statement.compile(dialect=dialect)
        expanded = compiled.construct_expanded_state()
        types = {key: value.type for key, value in compiled.binds.items()}
        for key, parameters in expanded.parameter_expansion.items():
            dtype = types[key]
            members = dtype.types if isinstance(dtype, TupleType) else (dtype,)
            types.update(
                (parameter, members[index % len(members)])
                for index, parameter in enumerate(parameters)
            )
        names = {}
        for ordinal, (key, value) in enumerate(expanded.parameters.items()):
            parameter = names[key] = f"{name}_p{ordinal}"
            self.parameters[parameter] = value
            self.parameter_types[parameter] = types[key]
        query = sqlglot.parse_one(expanded.statement, read="postgres")
        for placeholder in query.find_all(sqlglot.exp.Placeholder):
            placeholder.set("this", names[placeholder.this])
        self.sources[name] = query
        return relation

    def compile(self, expression):
        query = compiler.to_sqlglot(expression)
        # Source bindings precede Ibis's common expressions. PostgreSQL WITH
        # names are visible only to later siblings; appending a binding can even
        # resolve an earlier reference to an unrelated physical table of that name.
        bindings = [
            sqlglot.exp.CTE(
                this=source.copy(),
                alias=sqlglot.exp.TableAlias(this=sqlglot.exp.to_identifier(name)),
            )
            for name, source in self._used_sources(query).items()
        ]
        if bindings:
            existing = query.args.get("with_")
            query.set(
                "with_",
                sqlglot.exp.With(
                    expressions=[
                        *bindings,
                        *(existing.expressions if existing else ()),
                    ]
                ),
            )
        return query

    def _used_sources(self, query):
        selected = {}
        pending = [query]
        for expression in pending:
            for table in expression.find_all(sqlglot.exp.Table):
                name = table.name
                if name in self.sources and name not in selected:
                    selected[name] = self.sources[name]
                    pending.append(self.sources[name])
        return {
            name: source for name, source in self.sources.items() if name in selected
        }

    def compile_results(self, expressions, *, order_by=None):
        """Compile all record streams as one relational expression graph.

        Ibis can share common subexpressions only when it sees the whole graph.
        Each streamed record carries its relation name and a positional composite;
        the expression schema owns column names. No JSON aggregate or second SQL
        compiler is needed to combine the evidence and answer streams.
        """
        streams = [
            expression.select(
                result_name=ibis.literal(name),
                payload=row_to_json(
                    ibis.struct(
                        {field: expression[field] for field in expression.columns}
                    )
                ).cast("string"),
                **(
                    {
                        "stream_order": expression[order_by[name]]
                        if name in order_by
                        else ibis.null().cast("int64")
                    }
                    if order_by
                    else {}
                ),
            )
            for name, expression in expressions.items()
        ]
        result = ibis.union(*streams, distinct=False)
        if order_by:
            result = result.order_by("result_name", "stream_order")
        return self.compile(result)

    def statement(self, expression):
        return self._statement(self.compile(expression))

    def _statement(self, query):
        # A ledger created with LC_CTYPE=C only lowercases ASCII. Case-insensitive
        # predicates use the UTF-8 locale, while source ordering stays bytewise
        # for independently replayable literal extrema.
        query = query.copy()
        for lower in query.find_all(sqlglot.exp.Lower):
            lower.set(
                "this",
                sqlglot.exp.Collate(
                    this=lower.this,
                    expression=sqlglot.exp.to_identifier("C.UTF-8", quoted=True),
                ),
            )
        # SQLAlchemy text binds use colons. These are already compiled SQL
        # literals (including notes and time zones), not new bind parameters.
        sql = query.sql(dialect="postgres").replace(":", r"\:")
        parameters = []
        for name, value in self.parameters.items():
            marker = f"%({name})s"
            if marker in sql:
                sql = sql.replace(marker, f":{name}")
                parameters.append(
                    bindparam(name, value=value, type_=self.parameter_types.get(name))
                )
        return text(sql).bindparams(*parameters)

    async def execute(self, session, expression):
        return (await session.execute(self.statement(expression))).mappings().all()

    async def execute_results(self, session, expressions, *, order_by=None):
        result = {name: [] for name in expressions}
        # Only result streams with a declared presentation order need sorting.
        # Sorting the UNION also sorts every proof payload and can spill to disk.
        async for name, record in self.stream_results(session, expressions):
            result[name].append(record)
        for name, column in (order_by or {}).items():
            if name in result:
                result[name].sort(key=lambda record: record[column])
        return result

    async def stream_results(self, session, expressions, *, order_by=None):
        """Consume one compiled graph with cursor backpressure.

        The caller owns the transaction and the yielded rows. Closing this
        generator releases its cursor, including on cancellation. The collecting
        API above uses this same decoder; it intentionally retains full results.
        """
        if not expressions:
            return
        query = self.compile_results(expressions, order_by=order_by)
        schemas = {
            name: expression.schema() for name, expression in expressions.items()
        }
        stream = await session.stream(self._statement(query))
        try:
            async for row in stream.mappings():
                # Decode NUMERIC exactly, including inside each transport row.
                name = row["result_name"]
                record = json.loads(row["payload"], parse_float=Decimal)
                yield (
                    name,
                    {
                        field: _decode_record_value(
                            record[f"f{ordinal}"], schemas[name][field]
                        )
                        for ordinal, field in enumerate(expressions[name].columns, 1)
                    },
                )
        finally:
            await stream.close()


def _decode_record_value(value, dtype):
    if value is None:
        return None
    if dtype.is_decimal():
        return Decimal(value)
    if dtype.is_timestamp() and dtype.timezone:
        # ROW_TO_JSON uses the session timezone, unlike a typed asyncpg column.
        # Serialize the timestamp's declared zone, preserving its exact instant.
        return (
            datetime.fromisoformat(value)
            .astimezone(ZoneInfo(dtype.timezone))
            .isoformat()
        )
    return value
