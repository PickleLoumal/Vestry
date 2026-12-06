"""Lazy PostgreSQL relations and their immediate evidence-member edges.

The expression graph is compiled before any business rows are read. A source
SELECT and a reused immutable result are bindings of the same Ibis compiler;
neither an execution error nor an unsupported expression changes the source.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from decimal import Decimal
from uuid import uuid4

import ibis
from ibis.expr import datatypes as dt
from sqlalchemy.sql import Select

from vestry.canonical_json import canonical_json_bytes
from vestry.postgres_decimal import decimal_quotient
from vestry.postgres_relations import PostgresRelations
from vestry.relational import DatabaseSelection, filter_relation
from vestry.vql import VqlQueryError
from vestry.vql.catalog import qualified_columns
from vestry.vql.contracts import SetUnion, TextSimilarity, View
from vestry.vql.metric_expression import ColumnExpression
from vestry.vql.quantity_types import (
    aggregate_shape,
    conversion_shape,
    filtered_columns,
    projected_columns,
    specialized_columns,
)


@ibis.udf.scalar.builtin
def array_to_json(value) -> dt.JSON:
    """PostgreSQL's lossless array encoding; no Python function is executed."""


@ibis.udf.scalar.builtin
def trim_scale(value: dt.decimal) -> dt.decimal:
    """Remove insignificant fractional zeros for PostgreSQL NUMERIC equality."""


@ibis.udf.scalar.builtin
def jsonb_extract_path_text(value: dt.JSON, key: str) -> str:
    """PostgreSQL JSONB scalar extraction, including exact decimal text."""


@ibis.udf.scalar.builtin
def json_extract_path_text(value: dt.JSON, key: str) -> str:
    """The corresponding PostgreSQL function for a JSON-typed source."""


@ibis.udf.scalar.builtin
def timezone(zone: str, value: dt.Timestamp(timezone="UTC")) -> dt.Timestamp():
    """PostgreSQL instant-to-local-calendar conversion, independent of session TZ."""


def nested_field(table, fields, name, shape):
    """Lower a declared object field through its existing physical parent."""
    parent = max(
        (key for key in fields if name.startswith(key + ".")),
        key=len,
    )
    value = table[fields[parent]]
    parts = name[len(parent) + 1 :].split(".")
    for key in parts[:-1]:
        value = value[key]
    child = value[parts[-1]]
    if not value.type().is_json() or shape.get("type") in {None, "object", "array"}:
        return child
    text = (
        jsonb_extract_path_text(value, parts[-1])
        if value.type().binary
        else json_extract_path_text(value, parts[-1])
    )
    dtype = (
        dt.Decimal()
        if shape.get("type") in {"quantity", "number"}
        else dt.int64
        if shape.get("type") == "integer"
        else dt.boolean
        if shape.get("type") == "boolean"
        else dt.date
        if shape.get("format") == "date"
        else dt.Timestamp(timezone="UTC")
        if shape.get("format") == "date-time"
        else dt.string
    )
    return text.cast(dtype)


def row_identity(columns):
    """Use declared relational keys, without sorting the source to number it."""
    if not columns:
        return ibis.literal("[]")
    key_values = [
        (trim_scale(column) if column.type().is_decimal() else column).cast("string")
        for column in columns
    ]
    return array_to_json(ibis.array(key_values)).cast("string")


def sql_field_shape(dtype):
    return {
        "type": "number"
        if dtype.is_numeric()
        else "boolean"
        if dtype.is_boolean()
        else "string",
        **(
            {"format": "date"}
            if dtype.is_date()
            else {"format": "date-time"}
            if dtype.is_timestamp()
            else {}
        ),
    }


@dataclass(frozen=True, eq=False)
class NativeSource:
    statement: Select
    keys: tuple[str, ...]
    capture: Callable[[list[dict]], dict]
    fields: Mapping[str, str] = dataclass_field(default_factory=dict)
    scope: Mapping = dataclass_field(default_factory=dict)
    unique_keys: tuple[tuple[str, ...], ...] = ()
    constants: Mapping = dataclass_field(default_factory=dict)
    selection: DatabaseSelection | None = None


@dataclass
class InputRelation:
    # Projection and join inputs are already present in the selected record.
    # Aggregation retains its contributing relation and the group identity.
    columns: dict
    relation: object | None = None
    result_field: str = "__row"
    selection_columns: tuple[str, ...] | None = None
    selection_position: str | None = None
    selection_rows: tuple[int | None, int | None] | None = None

    def records(self, selected, *, complete):
        records = selected if self.relation is None else self.relation
        if self.relation is not None and (
            not complete or self.selection_rows is not None
        ):
            if self.selection_columns is None:
                keys = selected.select("__row")
                records = records.semi_join(
                    keys, records[self.result_field] == keys["__row"]
                )
            else:
                keys = selected.select(
                    **{c: selected[c] for c in self.selection_columns},
                    **(
                        {self.selection_position: selected[self.selection_position]}
                        if self.selection_position
                        else {}
                    ),
                    __selected=ibis.literal(True),
                ).distinct()
                conditions = [
                    records[c].identical_to(keys[c]) for c in self.selection_columns
                ]
                if self.selection_rows is not None:
                    start, end = self.selection_rows
                    offset = (
                        records[self.selection_position] - keys[self.selection_position]
                    )
                    frame = ibis.literal(True)
                    if start is not None:
                        frame &= offset >= start
                    if end is not None:
                        frame &= offset <= end
                    conditions.append(frame | (offset == 0))
                records = records.semi_join(keys, conditions or [ibis.literal(True)])
        return records

    def select(self, selected, *, complete):
        records = self.records(selected, complete=complete)
        return records.select(
            __result_row=records[self.result_field],
            **{name: records[field] for name, field in self.columns.items()},
        )


@dataclass
class Node:
    values: object
    fields: dict
    # Immediate inputs carry their records, not keys requiring a source rejoin.
    # Edge occurrences retain multiplicity; source records are stored once.
    parents: dict = dataclass_field(default_factory=dict)
    derived_fields: dict = dataclass_field(default_factory=dict)
    order_column: str | None = None
    schema: dict = dataclass_field(default_factory=dict)
    scope: dict = dataclass_field(default_factory=dict)
    unique_keys: tuple[frozenset[str], ...] = ()
    row_count: int | None = None
    memberships: dict = dataclass_field(default_factory=dict)
    context_streams: dict = dataclass_field(default_factory=dict)
    analysis: dict = dataclass_field(default_factory=dict)
    quantity_parameters: dict = dataclass_field(default_factory=dict)
    # Selection inputs determine membership without contributing output columns.
    # Their complete selected scope is required even for an empty/anti result.
    selections: tuple[str, ...] = ()
    operation: object | None = None
    type_sources: dict = dataclass_field(default_factory=dict)
    metric_type: object | None = None
    column_types: dict = dataclass_field(default_factory=dict)
    evidence_fields: dict = dataclass_field(init=False, repr=False)
    evidence_schema: dict = dataclass_field(init=False, repr=False)

    def __post_init__(self):
        self.schema = dict(self.schema)
        for shape in tuple(self.schema.values()):
            for key in ("unit_field", "currency_field", "per_unit_field"):
                if key in shape and shape[key] not in self.schema:
                    coordinate = shape[key]
                    self.schema[coordinate] = sql_field_shape(
                        self.values[self.fields[coordinate]].type()
                    )
        for name, physical in self.fields.items():
            self.quantity_parameters.setdefault(name, self.values[physical].op())
        # Projection changes the public relation, not its computed source types.
        # Keep references to the original maps, without copying rows or types.
        self.evidence_fields = self.fields
        self.evidence_schema = self.schema

    def project(self, selected):
        self.schema = projected_columns(self.schema, selected)
        self.fields = {name: self.fields[name] for name in self.schema}
        self.unique_keys = tuple(
            key for key in self.unique_keys if key <= self.fields.keys()
        )
        self.quantity_parameters = {
            name: self.quantity_parameters[name] for name in self.fields
        }


@dataclass
class TextMatchScope:
    source: str
    predicates: tuple
    queries: dict[str, set[str]] = dataclass_field(default_factory=dict)
    scores: dict | None = None


def text_match_scopes(operations, schemas):
    """Group probes with the same input relation and candidate population."""
    groups, by_view = {}, {}
    for view in operations:
        if not isinstance(view, View):
            continue
        probes = [op for op in view.derive if isinstance(op, TextSimilarity)]
        if not probes:
            continue
        incoming = schemas[view.source].keys() - {op.name for op in view.derive}
        where = tuple(p for p in view.where if p.fields <= incoming)
        key = (
            view.source,
            canonical_json_bytes([p.model_dump(mode="json") for p in where]),
        )
        if key not in groups:
            groups[key] = TextMatchScope(view.source, where)
        scope = by_view[view.name] = groups[key]
        for probe in probes:
            scope.queries.setdefault(probe.field, set()).add(probe.query)
    return by_view


class NativePlan:
    def __init__(self, *, match_scopes=None):
        self.match_scopes = match_scopes or {}
        self.postgres = PostgresRelations()
        self.nodes = {}
        self.constraints = {}
        self.sources = {}
        self.rate_paths = {}
        self.captured_nodes = set()
        self.presentation_columns = {}

    def union(self, operation, public_fields):
        from vestry.vql.set_analysis import compile_union

        return compile_union(self, operation, public_fields)

    def analytic(self, operation):
        from vestry.vql.set_analysis import compile_window

        return compile_window(self, operation)

    def source(self, name, source, schema=None):
        if schema is not None:
            schema = specialized_columns(schema, source.constants)
        if source not in self.sources:
            table = self.postgres.bind(f"source_{len(self.sources)}", source.statement)
            self.sources[source] = (
                source.selection.select(table) if source.selection else table
            )
        table = self.sources[source]
        fields = dict(source.fields) or {name: name for name in table.columns}
        if schema is not None:
            nested = {
                name: nested_field(table, fields, name, shape)
                for name, shape in schema.items()
                if name not in fields
                and any(name.startswith(parent + ".") for parent in fields)
            }
            table = table.mutate(**nested)
            fields.update((name, name) for name in nested)
        table = table.mutate(
            __row=row_identity([table[fields[key]] for key in source.keys])
        )
        self.nodes[name] = Node(
            table,
            fields,
            schema={field: shape for field, shape in schema.items() if field in fields}
            if schema is not None
            else {
                field: sql_field_shape(table[column].type())
                for field, column in fields.items()
            },
            scope=dict(source.scope),
            unique_keys=tuple(frozenset(key) for key in source.unique_keys),
        )
        return self.nodes[name]

    def captured_result(self, name, item, observations, *, fields=None):
        """A completed result is an immutable input, not another ledger read."""
        from vestry.vql.value_bindings import _column, cell_value

        columns = {
            "__row": (dt.string, [str(i) for i in range(len(item["rows"]))]),
            "__ordinal": (dt.int64, list(range(len(item["rows"])))),
        }
        selected = {
            field: shape
            for field, shape in item["columns"].items()
            if fields is None or field in fields
        }
        fields, schema, type_sources = {}, dict(selected), {}
        for index, (field, shape) in enumerate(selected.items()):
            alias = fields[field] = f"f{index}"
            columns[alias] = _column(
                [cell_value(row, field, observations) for row in item["rows"]], shape
            )
            quantities = [
                observations.get(row["cells"].get(field)) for row in item["rows"]
            ]
            if shape.get("type") not in {"quantity", "number", "integer"}:
                continue
            shape = schema[field] = dict(shape)
            for key in ("unit", "currency", "per_unit"):
                if key in shape or key + "_field" in shape:
                    continue
                values = [
                    ("currency" if q.currency else q.unit or "1")
                    if key == "unit" and q is not None
                    else getattr(q, key)
                    if q is not None
                    else None
                    for q in quantities
                ]
                unique = set(values)
                if len(unique) == 1:
                    if values[0] is not None:
                        shape[key] = values[0]
                    continue
                if not any(values):
                    continue
                hidden = f"__{key}_{index}"
                columns[hidden] = (dt.string, values)
                fields[hidden] = hidden
                shape[key + "_field"] = hidden
                # This parameter belongs to the quantity fact's type. It is
                # not an additional source column in the public relation.
                type_sources[hidden] = None
                if key in {"unit", "per_unit"}:
                    shape[key + "_values"] = {
                        value: value for value in unique if value is not None
                    }
        table = self.postgres.bind_values(f"capture_{len(self.nodes)}", columns)
        self.nodes[name] = Node(
            table,
            fields,
            order_column="__ordinal",
            schema=schema,
            scope=dict(item["scope"]),
            row_count=len(item["rows"]),
            type_sources=type_sources,
        )
        self.captured_nodes.add(name)
        return self.nodes[name]

    def join(self, operation):
        left, right = self.nodes[operation.left], self.nodes[operation.right]
        lt, rt = left.values, right.values.view()
        for table, fields, side, unique in (
            (
                lt,
                [left.fields[f] for f in operation.on],
                "left",
                operation.cardinality in {"one_to_one", "one_to_many"},
            ),
            (
                rt,
                [right.fields[f] for f in operation.on.values()],
                "right",
                operation.cardinality in {"one_to_one", "many_to_one"},
            ),
        ):
            node = left if side == "left" else right
            join_fields = frozenset(
                operation.on if side == "left" else operation.on.values()
            )
            if unique and not any(key <= join_fields for key in node.unique_keys):
                present = table.filter([table[f].notnull() for f in fields])
                counts = present.aggregate(multiplicity=present.count(), by=fields)
                self.constraints[operation.name, side] = counts.filter(
                    counts.multiplicity > 1
                ).limit(1)
        joined = lt.join(
            rt,
            [
                lt[left.fields[a]] == rt[right.fields[b]]
                for a, b in operation.on.items()
            ],
            how=operation.how,
        )
        left_columns = {c: f"l{i}" for i, c in enumerate(lt.columns)}
        right_columns = {c: f"r{i}" for i, c in enumerate(rt.columns)}
        fields = {"left." + f: left_columns[c] for f, c in left.fields.items()}
        columns = {alias: lt[c] for c, alias in left_columns.items()}
        columns["__left"] = lt["__row"]
        if operation.how not in {"semi", "anti"}:
            fields.update(
                {"right." + f: right_columns[c] for f, c in right.fields.items()}
            )
            columns.update({alias: rt[c] for c, alias in right_columns.items()})
            columns["__right"] = rt["__row"]
        values = joined.select(**columns)
        identity = [values["__left"]]
        if "__right" in values.columns:
            identity.append(values["__right"])
        values = values.mutate(__row=row_identity(identity))
        parents = {operation.left: [InputRelation(left_columns)]}
        if "__right" in values.columns:
            parents.setdefault(operation.right, []).append(InputRelation(right_columns))
        schema = {
            **qualified_columns(left.schema, "left."),
            **(
                qualified_columns(right.schema, "right.")
                if operation.how not in {"semi", "anti"}
                else {}
            ),
        }
        keys = []
        left_keys = tuple(
            frozenset("left." + f for f in key) for key in left.unique_keys
        )
        right_keys = tuple(
            frozenset("right." + f for f in key) for key in right.unique_keys
        )
        right_unique = any(
            key <= set(operation.on.values()) for key in right.unique_keys
        )
        left_unique = any(key <= set(operation.on) for key in left.unique_keys)
        if operation.how in {"semi", "anti"} or right_unique:
            keys.extend(left_keys)
        if operation.how == "inner" and left_unique:
            keys.extend(right_keys)
        if operation.how not in {"semi", "anti"}:
            keys.extend(a | b for a in left_keys for b in right_keys)
        parameters = {
            "left." + field: identity
            for field, identity in left.quantity_parameters.items()
        }
        if operation.how not in {"semi", "anti"}:
            parameters.update(
                {
                    "right." + field: identity
                    for field, identity in right.quantity_parameters.items()
                }
            )
            for left_key, right_key in operation.on.items():
                parameters["right." + right_key] = parameters["left." + left_key]
        self.nodes[operation.name] = Node(
            values,
            fields,
            parents,
            schema=schema,
            unique_keys=tuple(keys),
            quantity_parameters=parameters,
            selections=(operation.right,) if operation.how in {"semi", "anti"} else (),
            operation=operation,
        )
        self.presentation_columns[operation.name] = tuple(
            ["__row", "__left"] + (["__right"] if "__right" in values.columns else [])
        )
        return self.nodes[operation.name]

    def metric(self, operation):
        """Scalar expressions stay in the same graph as their source reductions."""
        from vestry.vql.column_expression import sql_expression

        inputs, parents, identities, coordinate_inputs = [], {}, [], []
        scalar_relations = all(
            self.nodes[operand.source].row_count == 1
            for operand in operation.bound.operands.values()
        )
        relation = None
        operand_columns = {}
        for operand in operation.bound.operands.values():
            node = self.nodes[operand.source]
            shape = node.schema[operand.field]
            dimensions = [
                shape[key]
                for key in ("unit_field", "currency_field", "per_unit_field")
                if key in shape
            ]
            identities.append(
                {field: node.quantity_parameters[field] for field in dimensions}
            )
            if node.row_count is not None and node.row_count > 1:
                raise VqlQueryError(
                    f"Metric input requires one row from {operand.source!r}"
                )
            if scalar_relations:
                if operand.source not in operand_columns:
                    selected = node.values.view()
                    columns = {
                        field: f"s{len(operand_columns)}_{index}"
                        for index, field in enumerate(node.values.columns)
                    }
                    selected = selected.select(
                        **{alias: selected[field] for field, alias in columns.items()}
                    )
                    operand_columns[operand.source] = columns
                    relation = (
                        selected if relation is None else relation.cross_join(selected)
                    )
                inputs.append(
                    operand_columns[operand.source][node.fields[operand.field]]
                )
                coordinate_inputs.append(
                    {
                        field: operand_columns[operand.source][node.fields[field]]
                        for field in dimensions
                    }
                )
            else:
                inputs.append(
                    node.values.select(node.fields[operand.field]).as_scalar()
                )
                coordinate_inputs.append(
                    {
                        field: node.values.select(node.fields[field]).as_scalar()
                        for field in dimensions
                    }
                )
            if operand.source not in parents:
                members = node.values.mutate(__result_row=ibis.literal("[]"))
                parents[operand.source] = [
                    InputRelation(
                        {column: column for column in node.values.columns},
                        members,
                        "__result_row",
                    )
                ]
        value = sql_expression(
            operation.bound.expression,
            [relation[name] for name in inputs] if relation is not None else inputs,
        )
        from vestry.vql.quantity_types import expression_type

        shapes = [
            self.nodes[operand.source].schema[operand.field]
            for operand in operation.bound.operands.values()
        ]
        location = f"Metric {operation.name!r} ({operation.expression})"
        quantity = expression_type(
            operation.bound.expression,
            shapes,
            identities=identities,
            location=location,
        )
        coordinates = {
            target: relation[coordinate_inputs[index][field]]
            if relation is not None
            else coordinate_inputs[index][field]
            for target, (index, field) in quantity.coordinates.items()
        }
        table = (
            relation.select(value=value, **coordinates)
            if relation is not None
            else value.name("value").as_table().mutate(**coordinates)
        ).mutate(__row=ibis.literal("[]"))
        self.nodes[operation.name] = Node(
            table,
            {"value": "value", **{field: field for field in coordinates}},
            parents,
            schema={"value": quantity.shape},
            quantity_parameters=quantity.identities,
            unique_keys=(frozenset(),),
            row_count=1,
            metric_type=quantity,
            operation=operation,
        )
        self.presentation_columns[operation.name] = (
            "__row",
            *self.nodes[operation.name].fields.values(),
        )
        return self.nodes[operation.name]

    async def currency_paths(self, operation, session):
        """Read the FX topology once, without amounts or rate values.

        The canonical domain resolver selects paths; SQL reads their dated rate
        values and performs every conversion as part of the source query.
        """
        from vestry.domain.fx import MissingFxRatesError, resolve_rate_path
        from vestry.query_session import read_source

        rates = self.nodes[operation.rates]
        key = (operation.rates, operation.currency)
        if key in self.rate_paths:
            return
        table = rates.values

        async def topology():
            statement = self.postgres.statement(
                table.select(
                    base=table[rates.fields["base_currency"]],
                    quote=table[rates.fields["quote_currency"]],
                ).distinct()
            )
            return [
                (row.base, row.quote)
                for row in (await session.execute(statement)).all()
            ]

        pairs, _ = await read_source(("fx_topology", table), topology)
        snapshot = dict.fromkeys(pairs, True)
        paths = {}
        for currency in sorted(
            {c for pair in pairs for c in pair} | {operation.currency}
        ):
            try:
                paths[currency] = resolve_rate_path(
                    from_currency=currency,
                    to_currency=operation.currency,
                    reporting_currency=rates.scope["reporting_currency"],
                    rate_snapshot=snapshot,
                )
            except MissingFxRatesError:
                continue
        self.rate_paths[key] = paths

    def _currency(self, operation, table, fields, schema):
        from vestry.vql.column_expression import sql_expression

        shape = schema[operation.field]
        if shape.get("currency_field"):
            currency = table[fields[shape["currency_field"]]]
        elif shape.get("currency"):
            currency = ibis.literal(shape["currency"])
        else:
            raise VqlQueryError(
                "convert_currency requires a currency-valued input; "
                f"{operation.field!r} has unit {shape.get('unit')!r} "
                "and no source currency"
            )
        rates = self.nodes[operation.rates]
        rt = rates.values
        clauses, dependencies = [], []
        for original, path in self.rate_paths[
            operation.rates, operation.currency
        ].items():
            inputs, pairs = [table[fields[operation.field]]], []

            def operand(pair, pairs=pairs, inputs=inputs):
                pairs.append(pair)
                selected = rt.filter(
                    (rt[rates.fields["base_currency"]] == pair[0])
                    & (rt[rates.fields["quote_currency"]] == pair[1])
                )
                inputs.append(selected.select(rates.fields["rate"]).as_scalar())
                return f"x{len(inputs) - 1}"

            rate = path.expression(operand)
            value = sql_expression(
                "x0" if rate == "1" else f"x0*{rate}",
                inputs,
                rounding_mode="ROUND_HALF_UP",
                precision=28,
            )
            clauses.append((currency == original, value))
            dependencies.extend((original, pair) for pair in dict.fromkeys(pairs))
        value = ibis.cases(*clauses, else_=ibis.null().cast(dt.decimal))
        return value, (operation.rates, currency, dependencies)

    async def match_scores(self, scope, session):
        """Evaluate the shared Unicode kernel once per distinct non-null input.

        Each selected field crosses the SQL boundary as one dictionary, even when
        several authored queries score it. Source-only predicates commute with the
        derivation; results are joined back by value within the owning snapshot.
        """
        from vestry.vql.text_match import prepare_texts, text_similarity

        source = self.nodes[scope.source]
        selected = filter_relation(source.values, scope.predicates, source.fields)
        fields = list(scope.queries)
        scans = {}
        for index, field in enumerate(fields):
            values = selected[source.fields[field]]
            scans[f"terms_{index}"] = (
                selected.filter(values.notnull()).select(text=values).distinct()
            )
        texts = {stream: [] for stream in scans}
        async for stream, row in self.postgres.stream_results(session, scans):
            texts[stream].append(row["text"])

        lookup = {}
        for index, field in enumerate(fields):
            candidates = prepare_texts(texts[f"terms_{index}"])
            distinct_candidates = set(candidates.values())
            columns = {"text": (dt.string, list(candidates))}
            feature_columns = {}
            aliases = {}
            for raw, query in prepare_texts(sorted(scope.queries[field])).items():
                if query not in feature_columns:
                    scores = {
                        candidate: Decimal(str(text_similarity(query, candidate).score))
                        for candidate in distinct_candidates
                    }
                    alias = feature_columns[query] = f"s{len(feature_columns)}"
                    columns[alias] = (
                        dt.decimal,
                        [scores[c] for c in candidates.values()],
                    )
                aliases[raw] = feature_columns[query]
            table = self.postgres.bind_values(
                f"terms_{len(self.nodes)}_{index}", columns
            )
            lookup[field] = (table, aliases)
        return lookup

    def view(self, operation):
        source = self.nodes[operation.source]
        table, fields = source.values, dict(source.fields)
        derived_fields = {}
        schema = dict(source.schema)
        parameters = dict(source.quantity_parameters)
        type_sources = dict(source.type_sources)
        column_types = {}
        rate_dependencies = []
        joined_scores = {}
        for index, derivation in enumerate(operation.derive):
            from vestry.vql.contracts import (
                CurrencyConversion,
                DateBucket,
                PeriodEquivalent,
            )

            if not isinstance(
                derivation,
                (
                    DateBucket,
                    ColumnExpression,
                    CurrencyConversion,
                    PeriodEquivalent,
                    TextSimilarity,
                ),
            ):
                raise VqlQueryError(
                    "Quantity expressions require source-owned unit bindings"
                )
            column = f"__derived_{len(self.nodes)}_{index}"
            coordinates = {}
            if isinstance(derivation, ColumnExpression):
                from vestry.vql.column_expression import sql_expression
                from vestry.vql.quantity_types import expression_type

                shapes = [schema[f] for f in derivation.fields]
                quantity = expression_type(
                    derivation.expression,
                    shapes,
                    prefix=column,
                    location=f"View {operation.name!r}, field {derivation.name!r}",
                    identities=[
                        {
                            shape[key]: parameters[shape[key]]
                            for key in (
                                "unit_field",
                                "currency_field",
                                "per_unit_field",
                            )
                            if key in shape
                        }
                        for shape in shapes
                    ],
                )
                schema[derivation.name] = quantity.shape
                column_types[derivation.name] = quantity
                parameters.update(quantity.identities)
                coordinates = {
                    target: table[fields[field]]
                    for target, (_, field) in quantity.coordinates.items()
                }
                type_sources.update(
                    (target, type_sources.get(field, field))
                    for target, (_, field) in quantity.coordinates.items()
                )
                value = sql_expression(
                    derivation.expression,
                    [table[fields[field]] for field in derivation.fields],
                )
            elif isinstance(derivation, TextSimilarity):
                if derivation.field not in joined_scores:
                    scores, aliases = self.match_scopes[operation.name].scores[
                        derivation.field
                    ]
                    key = fields[derivation.field]
                    joined = table.left_join(scores, table[key] == scores["text"])
                    columns = {
                        query: f"{column}_{alias}" for query, alias in aliases.items()
                    }
                    table = joined.select(
                        table,
                        **{columns[q]: scores[alias] for q, alias in aliases.items()},
                    )
                    joined_scores[derivation.field] = columns
                schema[derivation.name] = {"type": "quantity", "unit": "ratio"}
                value = table[joined_scores[derivation.field][derivation.query]]
            elif isinstance(derivation, PeriodEquivalent):
                from vestry.attribution.formula_semantics import (
                    period_conversion_expression,
                )
                from vestry.vql.column_expression import sql_expression

                shape = schema[derivation.field]
                if shape.get("per_unit_field"):
                    period = table[fields[shape["per_unit_field"]]]
                    cases = []
                    for original, unit in shape["per_unit_values"].items():
                        try:
                            expression = period_conversion_expression(
                                unit, derivation.per_unit
                            )
                        except ValueError:
                            continue
                        cases.append(
                            (
                                period == original,
                                sql_expression(
                                    expression,
                                    [table[fields[derivation.field]]],
                                    precision=28,
                                ),
                            )
                        )
                    value = ibis.cases(*cases, else_=ibis.null().cast(dt.decimal))
                else:
                    expression = period_conversion_expression(
                        shape.get("per_unit"), derivation.per_unit
                    )
                    value = sql_expression(
                        expression, [table[fields[derivation.field]]], precision=28
                    )
                schema[derivation.name] = conversion_shape(shape, derivation)
            elif isinstance(derivation, CurrencyConversion):
                value, dependency = self._currency(derivation, table, fields, schema)
                rate_dependencies.append(dependency)
                schema[derivation.name] = conversion_shape(
                    schema[derivation.field], derivation
                )
            else:
                schema[derivation.name] = {"type": "string", "format": "date"}
                value = table[fields[derivation.field]]
                if value.type().is_timestamp():
                    if value.type().timezone:
                        value = timezone(derivation.timezone, value)
                    value = value.date()
                value = value.truncate(
                    {
                        "year": "Y",
                        "quarter": "Q",
                        "month": "M",
                        "week": "W",
                        "day": "D",
                    }[derivation.unit]
                )
            table = table.mutate(**{column: value}, **coordinates)
            fields.update({field: field for field in coordinates})
            fields[derivation.name] = column
            derived_fields[derivation.name] = column
        selected = filter_relation(table, operation.where, fields)
        schema = filtered_columns(schema, operation.where, identities=parameters)
        if operation.group_by or operation.aggregates:
            order_column = None
            groups = {
                f"g{i}": selected[fields[f]] for i, f in enumerate(operation.group_by)
            }
            metrics = {}
            if source.order_column:
                order_column = "__group_order"
                metrics[order_column] = selected[source.order_column].min()
            output_fields = {f: f"g{i}" for i, f in enumerate(operation.group_by)}
            aggregate_shapes = {}
            for index, aggregate in enumerate(operation.aggregates):
                operand = (
                    selected[fields[aggregate.field]] if aggregate.field else selected
                )
                alias = f"a{index}"
                output_fields[aggregate.name] = alias
                if aggregate.op == "median":
                    from vestry.postgres_decimal import decimal_median

                    metrics[alias] = decimal_median(operand)
                else:
                    metrics[alias] = getattr(
                        operand, "sum" if aggregate.op == "mean" else aggregate.op
                    )()
                if aggregate.op == "mean":
                    metrics[f"n{index}"] = operand.count()
                shape = aggregate_shape(
                    schema[aggregate.field] if aggregate.field else {}, aggregate
                )
                for coordinate in ("unit", "currency", "per_unit"):
                    key = coordinate + "_field"
                    if key not in shape:
                        continue
                    if shape[key] in operation.group_by:
                        continue
                    hidden = f"__aggregate_{index}_{coordinate}"
                    type_sources[hidden] = type_sources.get(shape[key], shape[key])
                    output_fields[hidden] = hidden
                    coordinate = selected[fields[shape[key]]]
                    metrics[hidden] = (coordinate.nunique() == 1).ifelse(
                        coordinate.min(), coordinate.min(where=operand.notnull())
                    )
                    parameters[hidden] = parameters[shape[key]]
                    shape[key] = hidden
                aggregate_shapes[aggregate.name] = shape
            schema = {
                **{f: schema[f] for f in operation.group_by},
                **aggregate_shapes,
            }
            values = selected.aggregate(metrics, by=groups)
            values = values.mutate(
                **{
                    f"a{index}": decimal_quotient(
                        values[f"a{index}"], values[f"n{index}"]
                    )
                    for index, aggregate in enumerate(operation.aggregates)
                    if aggregate.op == "mean"
                }
            )
            values = values.mutate(__row=row_identity([values[c] for c in groups]))
            members = selected.mutate(
                __result_row=row_identity(
                    [selected[fields[f]] for f in operation.group_by]
                )
            )
            parent = InputRelation(
                {c: c for c in source.values.columns}, members, "__result_row"
            )
            fields = output_fields
        else:
            values = selected
            order_column = source.order_column
            parent = InputRelation({c: c for c in source.values.columns})
        values = filter_relation(values, operation.having, fields)
        schema = filtered_columns(schema, operation.having, identities=parameters)
        if operation.having and parent.relation is not None:
            keys = values.select("__row")
            parent.relation = parent.relation.semi_join(
                keys, parent.relation["__result_row"] == keys["__row"]
            )
        if operation.order_by:
            order_column = f"__order_{len(self.nodes)}"
            values = values.mutate(
                **{
                    order_column: ibis.row_number().over(
                        order_by=[
                            values[fields[o.field]].desc(nulls_first=False)
                            if o.descending
                            else values[fields[o.field]].asc(nulls_first=False)
                            for o in operation.order_by
                        ]
                    )
                }
            )
        if operation.limit is not None:
            if order_column:
                values = values.order_by(order_column)
            values = values.limit(operation.limit)
            if parent.relation is not None:
                keys = values.select("__row")
                parent.relation = parent.relation.semi_join(
                    keys, parent.relation["__result_row"] == keys["__row"]
                )
        parents = {operation.source: [parent]}
        for rate_name, currency, dependencies in rate_dependencies:
            if not dependencies:
                continue
            rate_node = self.nodes[rate_name]
            rt = rate_node.values.view()
            members = selected if parent.relation is None else parent.relation
            # Ibis rebases the original currency column through the selected
            # relation, including grouped member rows.
            conditions = [
                (currency == original)
                & (rt[rate_node.fields["base_currency"]] == pair[0])
                & (rt[rate_node.fields["quote_currency"]] == pair[1])
                for original, pair in dependencies
            ]
            joined = members.join(rt, ibis.or_(*conditions), how="inner")
            aliases = {c: f"fx_{len(parents)}_{i}" for i, c in enumerate(rt.columns)}
            edges = joined.select(
                __result_row=members[parent.result_field],
                **{alias: rt[c] for c, alias in aliases.items()},
            )
            parents.setdefault(rate_name, []).append(
                InputRelation(aliases, edges, "__result_row")
            )
        self.nodes[operation.name] = Node(
            values,
            fields,
            parents,
            derived_fields,
            order_column,
            schema,
            dict(source.scope),
            tuple(
                key
                for key in (
                    (frozenset(operation.group_by),)
                    if operation.group_by or operation.aggregates
                    else source.unique_keys
                )
                if key <= fields.keys()
            ),
            row_count=(
                0
                if operation.limit == 0
                else 1
                if operation.aggregates
                and not operation.group_by
                and not operation.having
                else None
            )
            if operation.group_by or operation.aggregates
            else (
                min(source.row_count, operation.limit)
                if operation.limit is not None and source.row_count is not None
                else source.row_count
            )
            if not operation.where
            else None,
            quantity_parameters={
                field: parameters[field] for field in fields if field in parameters
            },
            type_sources=type_sources,
            column_types=column_types,
            operation=operation,
        )
        if operation.columns is not None:
            self.nodes[operation.name].project(operation.columns)
        node = self.nodes[operation.name]
        self.presentation_columns[operation.name] = tuple(
            dict.fromkeys(
                ["__row"]
                + [f"g{i}" for i in range(len(operation.group_by))]
                + [f"a{i}" for i in range(len(operation.aggregates))]
                + [
                    node.evidence_fields[shape[key]]
                    for shape in node.evidence_schema.values()
                    for key in ("unit_field", "currency_field", "per_unit_field")
                    if key in shape and (operation.aggregates or operation.group_by)
                ]
                + ([order_column] if order_column else [])
            )
        )
        return self.nodes[operation.name]

    def streams(self, outputs):
        """Propagate selected records and retain value/selection dependencies."""
        required = {name: self.nodes[name].values for name in outputs}
        complete = set(outputs)
        streams = {}
        for name, node in reversed(self.nodes.items()):
            if name not in required:
                continue
            if name in self.captured_nodes:
                continue
            selected = (
                node.values
                if name in complete
                else required[name]
                .mutate(
                    __required_ordinal=ibis.row_number().over(
                        ibis.window(group_by="__row")
                    )
                )
                .filter(lambda rows: rows["__required_ordinal"] == 0)
                .drop("__required_ordinal")
            )
            streams[f"rows_{name}"] = (
                selected.select(*self.presentation_columns[name])
                if name in self.presentation_columns
                else selected
            )
            if node.derived_fields:
                relation = next(iter(node.parents.values()))[0]
                derived = relation.records(selected, complete=name in complete)
                streams[f"derived_{name}"] = derived.select(
                    __row=derived["__row"],
                    **{
                        field: derived[column]
                        for field, column in node.derived_fields.items()
                    },
                ).distinct()
            for field, relation in node.memberships.items():
                streams[f"members_{name}_{field}"] = relation.select(
                    selected, complete=name in complete
                ).select(result_row="__result_row", input_row="__row")
            for field, relation in node.context_streams.items():
                streams[f"context_{name}_{field}"] = relation.select(
                    selected, complete=name in complete
                ).drop("__result_row")
            for parent, inputs in node.parents.items():
                records = ibis.union(
                    *(
                        relation.select(selected, complete=name in complete)
                        for relation in inputs
                    ),
                    distinct=False,
                )
                records = records.filter(records["__row"].notnull())
                if isinstance(node.operation, SetUnion) or (
                    isinstance(node.operation, View)
                    and (node.operation.aggregates or node.operation.group_by)
                ):
                    streams[f"edges_{name}_{parent}"] = records.select(
                        result_row="__result_row", input_row="__row"
                    )
                if parent not in complete:
                    # These are already filtered, typed parent records. A key
                    # semi-join would reread the unfiltered source at every edge.
                    rows = records.select(*self.nodes[parent].values.columns)
                    required[parent] = (
                        required[parent].union(rows, distinct=False)
                        if parent in required
                        else rows
                    )
            for parent in node.selections:
                required[parent] = self.nodes[parent].values
                complete.add(parent)
        for (name, side), expression in self.constraints.items():
            streams[f"cardinality_{name}_{side}"] = expression
        # A private identity-only view with one grouping consumer is already
        # represented by that consumer's membership edge stream. Transfer its
        # keys once; reconstruct the view without repeating values or SQL work.
        self.forwarded_rows = {}
        consumers = {name: [] for name in self.nodes}
        for child, node in self.nodes.items():
            for parent in node.parents:
                consumers[parent].append(child)
        for name, children in consumers.items():
            row_stream = f"rows_{name}"
            if name in complete or len(children) != 1 or row_stream not in streams:
                continue
            node = self.nodes[name]
            child = children[0]
            edge_stream = f"edges_{child}_{name}"
            if (
                isinstance(node.operation, View)
                and not node.operation.derive
                and not node.operation.group_by
                and not node.operation.aggregates
                and tuple(streams[row_stream].columns) == ("__row",)
                and edge_stream in streams
            ):
                self.forwarded_rows[row_stream] = edge_stream
                del streams[row_stream]
        return streams

    async def execute(self, session, outputs):
        rows = await self.postgres.execute_results(
            session,
            self.streams(outputs),
            order_by={
                f"rows_{name}": self.nodes[name].order_column
                for name in outputs
                if self.nodes[name].order_column
            },
        )
        for name, edges in self.forwarded_rows.items():
            rows[name] = [
                {"__row": key}
                for key in sorted({row["input_row"] for row in rows[edges]})
            ]
        for name, side in self.constraints:
            if rows[f"cardinality_{name}_{side}"]:
                raise VqlQueryError(f"Join {side} keys violate declared cardinality")
        return rows

    async def bind(
        self, *, engine, prepared, sources, streams, output, observations, captured
    ):
        """Bind SQL values and immediate members without reexecuting arithmetic."""
        from vestry.query_session import read_source
        from vestry.vql.contracts import (
            Analytic,
            CurrencyConversion,
            Join,
            Metric,
            PeriodEquivalent,
            SetUnion,
        )
        from vestry.vql.results import (
            CapturedSource,
            bind_view_scope,
            project_view_columns,
        )

        coordinates = {
            name: {str(i): row for i, row in enumerate(item["rows"])}
            for name, item in captured.items()
        }
        items = output["items"]
        # Alias branches can select overlapping subsets of the same source.
        # Capture their union once; occurrence edges retain each branch's bag.
        members = {}
        for name, source in sources.items():
            members.setdefault(source, {}).update(
                (row["__row"], row) for row in streams.get(f"rows_{name}", [])
            )
        captures = {}

        async def identify_relation():
            return uuid4().hex

        for read in prepared.plan.reads:
            name = read.query.name
            identity = sources[name]
            records = [row for _, row in sorted(members[identity].items())]
            if identity not in captures:

                async def capture_source(read=read, identity=identity, records=records):
                    # QuerySession owns read revision and write invalidation.
                    # Selection and projection change the capture, not its facts.
                    source_id, _ = await read_source(
                        (
                            "native_source",
                            read.relation.producer,
                            read.relation.rows,
                            canonical_json_bytes(
                                read.parameters.model_dump(mode="json")
                            ),
                        ),
                        identify_relation,
                    )
                    return CapturedSource.capture(
                        read.relation,
                        read.parameters.model_dump(mode="json"),
                        identity.capture(
                            [
                                {
                                    key: value
                                    for key, value in row.items()
                                    if key in identity.statement.selected_columns
                                }
                                for row in records
                            ]
                        ),
                        row_identities=(
                            f"{source_id}:{row['__row']}" for row in records
                        ),
                    )

                # The descriptor already belongs to this run's immutable read.
                # Selected primary keys identify its closure; aliases and output
                # composition do not create another source or another proof.
                capture, _ = await read_source(
                    ("native_capture", identity, tuple(sorted(members[identity]))),
                    capture_source,
                )
                captures[identity] = capture, len(output["sources"])
                output["sources"].append(capture.node)
                output["read_sources"].append(len(output["sources"]) - 1)
            capture, index = captures[identity]
            bound = capture.bind(
                (read.relation.domain, read.relation.view),
                read.relation,
                index,
                observations,
                fields=prepared.plan.evidence_fields.get(name, frozenset()),
            )
            coordinates[name] = {
                raw["__row"]: row
                for raw, row in zip(records, bound["rows"], strict=True)
            }
            # A caller's alias and unrelated outputs do not change this table.
            # Its selected occurrence order does; writes invalidate the read owner.
            result_id, _ = await read_source(
                (
                    "native_relation",
                    capture.capture_id,
                    read.relation.domain,
                    read.relation.view,
                    tuple(row["__row"] for row in streams.get(f"rows_{name}", [])),
                ),
                identify_relation,
            )
            items[name] = {
                **bound,
                "result_id": result_id,
                "rows": [
                    coordinates[name][row["__row"]]
                    for row in streams.get(f"rows_{name}", [])
                ],
            }
        for name, node in self.nodes.items():
            operation = node.operation
            if operation is None:
                continue
            records = streams.get(f"rows_{name}", [])
            if isinstance(operation, Metric):
                from vestry.vql.metrics import bind_metric

                item = bind_metric(
                    operation,
                    items,
                    observations,
                    output,
                    records[0]["value"],
                    node.metric_type,
                    records[0],
                )
            elif isinstance(operation, (SetUnion, Analytic)):
                from vestry.vql.set_analysis import bind_set_analysis

                item = bind_set_analysis(
                    operation,
                    items,
                    coordinates,
                    records,
                    streams,
                    observations,
                    output,
                    node.evidence_schema,
                    self.nodes[name].fields,
                    self.nodes[name].analysis,
                )
            elif isinstance(operation, Join):
                item = engine._join(
                    operation,
                    items,
                    [
                        (
                            coordinates[operation.left][row["__left"]],
                            coordinates[operation.right][row["__right"]]
                            if row.get("__right") is not None
                            else None,
                        )
                        for row in records
                    ],
                )
            else:
                logical = prepared.plan.logical_views[name]
                source = items[operation.source]
                source_coordinates = coordinates[operation.source]
                if operation.derive:
                    derived = streams[f"derived_{name}"]
                    source = {
                        **source,
                        "rows": [source_coordinates[row["__row"]] for row in derived],
                    }
                    for derivation in operation.derive:
                        values = [row[derivation.name] for row in derived]
                        if isinstance(derivation, ColumnExpression):
                            from vestry.vql.column_expression import bind_column

                            source = bind_column(
                                derivation,
                                source,
                                observations,
                                output,
                                name,
                                values,
                                node.column_types[derivation.name],
                                node.column_types[derivation.name].public_shape(
                                    [node.type_sources] * len(derivation.fields)
                                ),
                            )
                        elif isinstance(
                            derivation, (CurrencyConversion, PeriodEquivalent)
                        ):
                            from vestry.vql.quantities import bind_quantity

                            source = bind_quantity(
                                derivation,
                                source,
                                items,
                                observations,
                                output,
                                name,
                                values,
                            )
                        else:
                            source = engine._bind_unary(
                                name, derivation, source, observations, output, values
                            )
                    source_coordinates = {
                        raw["__row"]: bound
                        for raw, bound in zip(derived, source["rows"], strict=True)
                    }
                grouped = bool(operation.aggregates or operation.group_by)
                item = bind_view_scope(source, logical)
                if grouped:
                    from vestry.vql.quantity_types import (
                        instantiate_aggregate,
                        resolved_shape,
                    )
                    from vestry.vql.value_bindings import cell_value

                    node = self.nodes[name]
                    members = {}
                    for edge in streams[f"edges_{name}_{operation.source}"]:
                        members.setdefault(edge["result_row"], []).append(
                            edge["input_row"]
                        )
                    groups = []
                    for row in records:
                        field_values = {
                            field: row[column]
                            for field, column in node.evidence_fields.items()
                        }
                        selected_members = [
                            source_coordinates[key]
                            for key in sorted(members.get(row["__row"], []))
                        ]
                        groups.append(
                            (
                                tuple(field_values[f] for f in operation.group_by),
                                selected_members,
                                field_values,
                                {
                                    a.name: instantiate_aggregate(
                                        a,
                                        [
                                            observations[member["cells"][a.field]]
                                            for member in selected_members
                                            if a.field
                                            and cell_value(
                                                member, a.field, observations
                                            )
                                            is not None
                                        ],
                                        resolved_shape(
                                            node.evidence_schema[a.name], field_values
                                        ),
                                        name,
                                    )
                                    for a in operation.aggregates
                                },
                            )
                        )
                    item = engine._aggregate(
                        operation,
                        item,
                        observations,
                        output,
                        groups,
                        node.evidence_schema,
                        node.type_sources,
                        where=item["scope"]["operators"][-1]["where"],
                    )
                else:
                    item["rows"] = [source_coordinates[row["__row"]] for row in records]
                if grouped and (
                    logical.having or logical.order_by or logical.limit is not None
                ):
                    item["scope"] = {
                        **item["scope"],
                        "operators": [
                            *item["scope"]["operators"],
                            logical.model_dump(
                                mode="json", include={"having", "order_by", "limit"}
                            ),
                        ],
                    }
                item = project_view_columns(
                    item, operation, prepared.plan.evidence_fields[name]
                )
            items[name] = item
            coordinates[name] = {
                raw["__row"]: row
                for raw, row in zip(records, item["rows"], strict=True)
            }
        return output
