"""Resolve relation and field identities without executing a data read."""

from dataclasses import dataclass, replace
from functools import partial
from graphlib import CycleError, TopologicalSorter

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticCustomError

from vestry.predicates import comparison_operand
from vestry.vql.catalog import (
    Catalog,
    Relation,
    dynamic_value_schema,
    qualified_columns,
)
from vestry.vql.contracts import (
    Aggregate,
    Analytic,
    AssumptionInput,
    CurrencyConversion,
    DateBucket,
    FactInput,
    Join,
    Metric,
    PeriodEquivalent,
    Predicate,
    PredicateGroup,
    Program,
    Query,
    Reuse,
    RowExpression,
    SetUnion,
    TextSimilarity,
    View,
    decode_parameters,
)
from vestry.vql.metric_expression import (
    ColumnExpression,
    Operand,
    RelationCall,
)
from vestry.vql.quantity_types import (
    aggregate_shape,
    conversion_shape,
    derived_shape,
    filtered_columns,
    numeric_shape,
    projected_columns,
    union_columns,
)
from vestry.vql.results import reused_columns
from vestry.vql.sources import DatabaseReader


@dataclass(frozen=True)
class Read:
    query: Query
    relation: Relation
    parameters: BaseModel
    where: tuple[Predicate | PredicateGroup, ...] = ()
    fields: frozenset[str] = frozenset()
    limit: int | None = None

    @property
    def effect(self):
        return self.relation.bound_effect(self.parameters)


@dataclass(frozen=True)
class Plan:
    reads: tuple[Read, ...]
    operators: tuple[Join | View | Metric | SetUnion | Analytic, ...]
    logical_views: dict[str, View]
    schemas: dict
    outputs: tuple[str, ...]
    detail_exports: tuple[tuple[str, Read], ...]
    consumed: frozenset[str]
    fields: dict[str, frozenset[str]]
    evidence_fields: dict[str, frozenset[str]]


@dataclass(frozen=True)
class PreparedQuery:
    program: Program
    plan: Plan
    reused: dict
    evidence_bindings: dict
    revised_source: dict | None = None


def operator_references(node):
    """Declared dependency identities with their authored field locations."""
    if isinstance(node, SetUnion):
        return tuple((("sources", i), source) for i, source in enumerate(node.sources))
    if isinstance(node, Analytic):
        return ((("source",), node.source),)
    if isinstance(node, Metric):
        return tuple(
            (("expression",), operand.source) for operand in node.bound.references
        ) + tuple((("expression",), source) for source in node.bound.rate_relations)
    if isinstance(node, Join):
        return (("left",), node.left), (("right",), node.right)
    if isinstance(node, View):
        return (
            (("source",), node.source),
            *(
                (("derive", i, "rates"), d.rates)
                for i, d in enumerate(node.derive)
                if isinstance(d, CurrencyConversion)
            ),
            *(
                (("derive", i, "expression"), source)
                for i, d in enumerate(node.derive)
                if isinstance(d, RowExpression)
                for source in d.bound.rate_relations
            ),
        )
    return ()


def compile_plan(program: Program, catalog: Catalog, reused: dict) -> Plan:
    schemas = {}
    reads = []
    binding_errors = []
    defaults = {}
    described_scopes = set()

    def scoped_field(source, owner, schema, name, *path, errors=None):
        if name in schema:
            return schema[name]
        # Dynamic map coordinates, such as category amounts by month, are
        # declared in the catalog rather than learned from a database probe.
        for prefix, shape in schema.items():
            declared = dynamic_value_schema(shape)
            if name.startswith(prefix + ".") and declared is not None:
                return declared
        relation = nodes[source]
        scope = (
            f"{source} ({relation.domain}.{relation.view})"
            if isinstance(relation, Query)
            else source
        )
        location = locations[owner]
        qualified = [
            field for field in (f"left.{name}", f"right.{name}") if field in schema
        ]
        message = "Unknown VQL field {field} in {scope}"
        context = {"field": repr(name), "scope": scope}
        related = next(
            (
                r
                for r in catalog
                if isinstance(relation, Query)
                and r.domain == relation.domain
                and r.view == name
                and r.view != relation.view
            ),
            None,
        )
        if related is not None:
            keys = [key for key in related.grain if key in schema]
            message += "; read {related}"
            context["related"] = f"{related.domain}.{related.view}"
            if keys:
                message += " joined on {keys}"
                context["keys"] = ", ".join(keys)
        elif qualified:
            message += "; qualify the field: {available}"
            context["available"] = ", ".join(qualified)
        elif (owner, scope) not in described_scopes:
            described_scopes.add((owner, scope))
            message += "; available: {available}"
            context["available"] = ", ".join(schema)
            if "where" in path and isinstance(relation, Query):
                params = catalog.resolve(
                    relation.domain, relation.view
                ).parameters.model_fields
                if "start_date" in params and "end_date" in params:
                    message += (
                        "; set the reporting window in source parameters.start_date "
                        "and parameters.end_date"
                    )
        detail = {
            "type": PydanticCustomError("unknown_field", message, context),
            "loc": location if len(location) > 2 else (*location, *path),
            "input": name,
        }
        if errors is None:
            raise ValidationError.from_exception_data("VQL field resolution", [detail])
        errors.append(detail)

    def bind_conditions(predicates, scope, owner, schema, errors, *path):
        bound = []
        for index, predicate in enumerate(predicates):
            location = (*path, index)
            if isinstance(predicate, PredicateGroup):
                children = bind_conditions(
                    predicate.predicates,
                    scope,
                    owner,
                    schema,
                    errors,
                    *location,
                    "predicates",
                )
                bound.append(predicate.model_copy(update={"predicates": children}))
                continue
            shape = scoped_field(
                scope, owner, schema, predicate.field, *location, "field", errors=errors
            )
            if shape is None:
                continue
            try:
                operands = []
                for branch in shape.get("anyOf", [shape]):
                    if branch.get("type") == "null":
                        continue
                    kind = branch.get("format")
                    if kind not in {"date", "date-time"}:
                        kind = branch.get("type")
                    operands.append(
                        comparison_operand(predicate.op, predicate.value, kind)
                    )
                value = operands[0] if operands else predicate.value
                if any(item != value for item in operands[1:]):
                    raise ValueError(
                        "comparison is ambiguous across the declared field types"
                    )
                bound.append(predicate.model_copy(update={"value": value}))
            except ValueError as exc:
                errors.append(
                    {
                        "type": PydanticCustomError(
                            "predicate_operand",
                            "{field}: {reason}",
                            {"field": predicate.field, "reason": str(exc)},
                        ),
                        "loc": (*locations[owner], *location, "value"),
                        "input": predicate.value,
                    }
                )

        return bound

    groups = tuple(program.relation_groups())
    nodes = {node.name: node for _, group in groups for node in group}
    locations = {
        node.name: (group_name, i)
        for group_name, group in groups
        for i, node in enumerate(group)
    }
    references = {name: operator_references(node) for name, node in nodes.items()}
    dependencies = {
        name: tuple(dict.fromkeys(source for _, source in values))
        for name, values in references.items()
    }
    missing = {}
    for name, values in references.items():
        for path, source in values:
            if source not in nodes:
                missing.setdefault((*locations[name], *path), set()).add(source)
    for i, name in enumerate(program.outputs or ()):
        if name not in nodes:
            missing[("outputs", i)] = {name}
    if missing:
        raise ValidationError.from_exception_data(
            "VQL relation dependencies",
            [
                {
                    "type": PydanticCustomError(
                        "unknown_relation",
                        "Unknown relation(s): {relations}",
                        {"relations": ", ".join(sorted(names))},
                    ),
                    "loc": path,
                    "input": sorted(names),
                }
                for path, names in missing.items()
            ],
        )
    consumed = {source for sources in dependencies.values() for source in sources}
    outputs = tuple(
        dict.fromkeys(
            program.outputs
            if program.outputs is not None
            else [name for name in nodes if name not in consumed]
        )
    )

    def add_node(node):
        nodes[node.name] = node
        dependencies[node.name] = tuple(
            dict.fromkeys(source for _, source in operator_references(node))
        )

    def temporary(stem):
        """Allocate compiler symbols in this plan without shadowing source names."""
        name = stem
        suffix = 0
        while name in nodes:
            suffix += 1
            name = f"{stem}_{suffix}"
        return name

    def conversion(call, name, field):
        if call.operation == "convert_currency":
            return CurrencyConversion(
                name=name,
                op=call.operation,
                field=field,
                currency=call.currency,
                rates=call.rates,
            )
        return PeriodEquivalent(
            name=name,
            op=call.operation,
            field=field,
            per_unit=call.per_unit,
        )

    def lower_columns(bound, name, derive, occupied, target=None):
        """Compose row arithmetic and conversions in the same relation."""

        def column_name():
            candidate = f"__expr_{name}_{len(derive)}"
            while candidate in occupied:
                candidate += "_"
            occupied.add(candidate)
            return candidate

        fields = []
        for operand in bound.operands.values():
            if isinstance(operand, Operand):
                fields.append(operand.field)
            else:
                source_field = lower_columns(operand.argument, name, derive, occupied)
                output_field = (
                    target if bound.expression == "x0" and target else column_name()
                )
                derive.append(conversion(operand, output_field, source_field))
                fields.append(output_field)
        if bound.expression == "x0" and (target is None or target == fields[0]):
            return fields[0]
        target = target or column_name()
        derive.append(
            ColumnExpression(
                name=target, expression=bound.expression, fields=tuple(fields)
            )
        )
        return target

    # Nested reductions and conversions become the existing SQL/proof operators.
    # A shared expression has one node regardless of how many metrics consume it.
    calls = {}

    def lower_scalar(bound, stem):
        operands = {}
        for reference, operand in bound.operands.items():
            if isinstance(operand, RelationCall):
                key = operand.key
                if key not in calls:
                    if operand.operation in {"period_equivalent", "convert_currency"}:
                        argument = lower_scalar(operand.argument, stem)
                        if argument.expression == "x0":
                            parent = next(iter(argument.operands.values()))
                        else:
                            parent_name = temporary(f"__expression_{stem}")
                            locations[parent_name] = (*locations[stem], "expression")
                            add_node(
                                Metric.model_construct(
                                    name=parent_name,
                                    expression=operand.argument.expression,
                                ).model_copy(update={"bound": argument})
                            )
                            parent = Operand(parent_name, "value")
                        name = temporary(f"__{operand.operation}_{stem}")
                        node = View.model_construct(
                            name=name,
                            source=parent.source,
                            derive=[conversion(operand, "value", parent.field)],
                            columns=["value"],
                        )
                    else:
                        name = temporary(f"__{operand.operation}_{stem}")
                        refs = operand.argument.references
                        derive = []
                        column = lower_columns(
                            operand.argument, name, derive, {r.field for r in refs}
                        )
                        node = View.model_construct(
                            name=name,
                            source=refs[0].source,
                            derive=derive,
                            aggregates=[
                                Aggregate(
                                    name="value", op=operand.operation, field=column
                                )
                            ],
                        )
                    locations[node.name] = (*locations[stem], "expression")
                    add_node(node)
                    calls[key] = Operand(name, "value")
                operand = calls[key]
            operands[reference] = operand
        return replace(bound, operands=operands)

    for metric in program.metrics:
        add_node(
            metric.model_copy(update={"bound": lower_scalar(metric.bound, metric.name)})
        )
    try:
        ordered = tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("VQL relation dependencies contain a cycle") from exc

    operators = []

    def bind_node(name, node, field_errors):
        if isinstance(node, (View, Analytic)):
            input_field = partial(scoped_field, node.source, node.name)
        if isinstance(node, Query):
            relation = catalog.resolve(node.domain, node.view)
            try:
                for key, factory in relation.parameter_defaults.items():
                    if key not in node.parameters and (key, factory) not in defaults:
                        defaults[key, factory] = factory()
                parameters = decode_parameters(
                    relation.parameters,
                    {
                        **{
                            key: defaults[key, factory]
                            for key, factory in relation.parameter_defaults.items()
                            if key not in node.parameters
                        },
                        **node.parameters,
                    },
                )
            except ValidationError as exc:
                binding_errors.extend(
                    [
                        {
                            **error,
                            "type": PydanticCustomError(
                                error["type"], error["msg"], error.get("ctx")
                            ),
                            "loc": (
                                "queries",
                                locations[node.name][1],
                                "parameters",
                                *error["loc"],
                            ),
                        }
                        for error in exc.errors()
                    ],
                )
            else:
                reads.append(Read(node, relation, parameters))
            schemas[name] = dict(relation.columns)
        elif isinstance(node, (Reuse, FactInput, AssumptionInput)):
            if name not in reused:
                raise ValueError(
                    "Result reuse requires an authenticated source snapshot"
                )
            bundle, source_name = reused[name]
            schemas[name] = reused_columns(bundle, source_name)
        elif isinstance(node, Metric):
            shapes = [
                scoped_field(
                    operand.source,
                    node.name,
                    schemas[operand.source],
                    operand.field,
                    "expression",
                    errors=field_errors,
                )
                for operand in node.bound.operands.values()
            ]
            if field_errors:
                return
            if not all(numeric_shape(shape) for shape in shapes):
                raise ValueError("Numeric expressions require numeric fields")
            # Discovery plans own field/dependency shape. The executable node
            # owns the financial expression type and its source parameters.
            schemas[name] = {"value": {"type": "quantity"}}
            operators.append(node)
        elif isinstance(node, SetUnion):
            schemas[node.name], _ = union_columns([schemas[s] for s in node.sources])
            operators.append(node)
        elif isinstance(node, Analytic):
            source = dict(schemas[node.source])
            for index, column in enumerate(node.partition_by):
                input_field(source, column, "partition_by", index, errors=field_errors)
            for index, order in enumerate(node.order_by):
                input_field(
                    source, order.field, "order_by", index, "field", errors=field_errors
                )
            result = dict(source)
            for index, function in enumerate(node.functions):
                if function.name in source:
                    raise ValueError("Window fields cannot replace source fields")
                shape = (
                    input_field(
                        source,
                        function.field,
                        "functions",
                        index,
                        "field",
                        errors=field_errors,
                    )
                    if function.field
                    else {}
                )
                if shape is None:
                    continue
                if function.op in {"sum", "mean"} and not numeric_shape(shape):
                    raise ValueError("Numeric window reductions require numeric fields")
                result[function.name] = derived_shape(
                    {"type": "quantity", "unit": "count"}
                    if function.op in {"count", "row_number", "rank", "dense_rank"}
                    else {
                        key: value
                        for key, value in shape.items()
                        if key
                        not in {"currency_field", "per_unit_field", "per_unit_values"}
                    },
                    function.name,
                )
            if field_errors:
                return
            schemas[node.name] = result
            operators.append(node)
        elif isinstance(node, Join):
            left, right = schemas[node.left], schemas[node.right]
            for a, b in node.on.items():
                scoped_field(
                    node.left, node.name, left, a, "on", a, errors=field_errors
                )
                scoped_field(
                    node.right, node.name, right, b, "on", a, errors=field_errors
                )
            if field_errors:
                return
            schemas[name] = {
                **qualified_columns(left, "left."),
                **(
                    qualified_columns(right, "right.")
                    if node.how not in {"semi", "anti"}
                    else {}
                ),
            }
            operators.append(node)
        else:
            source = dict(schemas[node.source])
            derive = []
            occupied = set(source) | {d.name for d in node.derive}
            authored_fields = [*source, *(d.name for d in node.derive)]
            for operation in node.derive:
                if isinstance(operation, RowExpression):
                    lower_columns(
                        operation.bound,
                        operation.name,
                        derive,
                        occupied,
                        target=operation.name,
                    )
                else:
                    derive.append(operation)
            node = node.model_copy(
                update={
                    "derive": derive,
                    "columns": authored_fields
                    if node.columns is None
                    and not (node.group_by or node.aggregates)
                    and len(derive) != len(node.derive)
                    else node.columns,
                }
            )
            for index, derivation in enumerate(node.derive):
                if isinstance(derivation, ColumnExpression):
                    for operand in derivation.fields:
                        input_field(source, operand, "derive", index)
                    source[derivation.name] = {
                        "type": "quantity",
                        "description": derivation.expression,
                    }
                    continue
                shape = input_field(source, derivation.field, "derive", index, "field")
                if isinstance(derivation, TextSimilarity):
                    if shape.get("type") != "string" or shape.get("format"):
                        raise ValueError("text_similarity requires a text field")
                    source[derivation.name] = {"type": "quantity", "unit": "ratio"}
                elif isinstance(derivation, DateBucket):
                    if shape.get("format") not in {"date", "date-time"}:
                        raise ValueError(
                            "date_bucket requires a calendar date or timestamp field"
                        )
                    source[derivation.name] = {"type": "string", "format": "date"}
                else:
                    if isinstance(derivation, CurrencyConversion):
                        for rate_field in ("rate", "base_currency", "quote_currency"):
                            scoped_field(
                                derivation.rates,
                                node.name,
                                schemas[derivation.rates],
                                rate_field,
                                "derive",
                                index,
                                "rates",
                            )
                    else:
                        if not any(
                            branch.get("type") in {"number", "integer", "quantity"}
                            for branch in (shape, *shape.get("anyOf", []))
                        ):
                            raise ValueError(
                                f"{derivation.op} requires a numeric field; "
                                f"{node.source}.{derivation.field} has schema {shape}"
                            )
                        if shape.get("per_unit"):
                            from vestry.quantities.formula_semantics import (
                                period_conversion_expression,
                            )

                            period_conversion_expression(
                                shape["per_unit"], derivation.per_unit
                            )
                    source[derivation.name] = conversion_shape(shape, derivation)
            where = bind_conditions(
                node.where, node.source, node.name, source, field_errors, "where"
            )
            source = filtered_columns(source, where)
            result = dict(source)
            if node.group_by or node.aggregates:
                result = {
                    f: input_field(source, f, "group_by", i, errors=field_errors)
                    for i, f in enumerate(node.group_by)
                }
                shapes = [
                    input_field(
                        source, agg.field, "aggregates", i, "field", errors=field_errors
                    )
                    if agg.field
                    else {}
                    for i, agg in enumerate(node.aggregates)
                ]
                if field_errors:
                    return
                if node.group_by:
                    result = projected_columns(source | result, result)
                    node = node.model_copy(
                        update={
                            "group_by": list(result),
                            "columns": node.columns
                            if node.columns is not None
                            else [*node.group_by, *(a.name for a in node.aggregates)],
                        }
                    )
                for index, (aggregate, shape) in enumerate(
                    zip(node.aggregates, shapes, strict=True)
                ):
                    if aggregate.op in {"sum", "mean"} and not numeric_shape(shape):
                        raise ValueError("Numeric aggregates require numeric fields")
                    result[aggregate.name] = aggregate_shape(shape, aggregate)
                    result_shape = result[aggregate.name]
                    for coordinate in (
                        "unit_field",
                        "currency_field",
                        "per_unit_field",
                    ):
                        if coordinate not in result_shape:
                            continue
                        original = result_shape[coordinate]
                        target = (
                            original
                            if original in node.group_by
                            else (
                                f"__aggregate_{index}_{coordinate.removesuffix('_field')}"
                            )
                        )
                        result_shape[coordinate] = target
                        result[target] = input_field(
                            source, original, "aggregates", index
                        )
            output_scope = (
                node.name if node.aggregates or node.group_by else node.source
            )
            for index, order in enumerate(node.order_by):
                scoped_field(
                    output_scope,
                    node.name,
                    result,
                    order.field,
                    "order_by",
                    index,
                    "field",
                    errors=field_errors,
                )
            having = bind_conditions(
                node.having, output_scope, node.name, result, field_errors, "having"
            )
            result = filtered_columns(result, having)
            if node.columns is not None:
                selected = {
                    field: scoped_field(
                        output_scope,
                        node.name,
                        result,
                        field,
                        "columns",
                        i,
                        errors=field_errors,
                    )
                    for i, field in enumerate(node.columns)
                }
                if field_errors:
                    return
                result = projected_columns(result | selected, node.columns)
            elif field_errors:
                return
            schemas[name] = result
            operators.append(node.model_copy(update={"where": where, "having": having}))

    for name in ordered:
        if any(source not in schemas for source in dependencies[name]):
            continue  # A prerequisite has already reported its authored error.
        field_errors = []
        bind_node(name, nodes[name], field_errors)
        binding_errors.extend(field_errors)
    if binding_errors:
        raise ValidationError.from_exception_data("VQL plan", binding_errors)
    if delivery := program.deliver:
        # Only authored queries bind parameters. Event views share the bound
        # model, so validation and diagnostics always belong to the author.
        for read in tuple(reads):
            for field in delivery.fields:
                if not read.relation.columns.get(field, {}).get("labels"):
                    raise ValueError(f"Unknown projection delivery field {field!r}")
            if delivery.include_events or (
                len(program.queries) > 1 and read.parameters.events
            ):
                name = temporary(f"{read.query.name}_events")
                relation = catalog.resolve("financial", "projection_events")
                event_view = read.query.model_copy(
                    update={"name": name, "view": "projection_events"}
                )
                add_node(event_view)
                schemas[name] = dict(relation.columns)
                reads.append(Read(event_view, relation, read.parameters))
                outputs += (name,)
    # Bind the whole submitted program once, then schedule only the dependency
    # closure consumed by its outputs and native presentation.
    required = set(outputs)
    pending = list(outputs)
    while pending:
        for source in dependencies[pending.pop()]:
            if source not in required:
                required.add(source)
                pending.append(source)
    reads = {read.query.name: read for read in reads if read.query.name in required}
    operators = [operator for operator in operators if operator.name in required]
    # Retain the logical selection for evidence before rewriting SQL operators.
    logical_views = {
        name: nodes[name] for name in required if isinstance(nodes[name], View)
    }
    consumers = {name: [] for name in required}
    for name in required:
        for source in dependencies[name]:
            consumers[source].append(name)

    # Track unselected detail rows before physical predicate/limit pushdown.
    unbounded = {
        name: {name}
        for name, read in reads.items()
        if read.relation.detail_output and not read.query.all_rows
    }
    for node in operators:
        if isinstance(node, Analytic) or (
            isinstance(node, View)
            and not (
                node.where or node.aggregates or node.group_by or node.limit is not None
            )
        ):
            unbounded[node.name] = unbounded.get(node.source, set())
        elif isinstance(node, Join) and node.how == "left":
            unbounded[node.name] = unbounded.get(node.left, set())
        elif isinstance(node, SetUnion):
            unbounded[node.name] = set().union(
                *(unbounded.get(source, ()) for source in node.sources)
            )
    detail_exports = tuple(
        (output, reads[source])
        for output in outputs
        for source in sorted(unbounded.get(output, ()))
    )

    def database_read(source, consumer):
        while source not in outputs and consumers[source] == [consumer]:
            if source in reads:
                read = reads[source]
                if isinstance(
                    read.relation.execute, DatabaseReader
                ) and read.relation.execute.accepts(read.parameters):
                    return read
                return None
            previous = nodes[source]
            if (
                not isinstance(previous, View)
                or previous.derive
                or previous.group_by
                or previous.aggregates
                or previous.limit is not None
            ):
                return None
            consumer, source = source, previous.source
        return None

    selections = {}
    for index, operator in enumerate(operators):
        if not isinstance(operator, View) or operator.derive:
            continue
        read = database_read(operator.source, operator.name)
        if read is None:
            continue
        pushed = tuple(
            p for p in operator.where if p.fields <= read.relation.execute.fields
        )
        if pushed:
            reads[read.query.name] = replace(read, where=(*read.where, *pushed))
            selections[index] = read.query.name, pushed

    # Propagate field demand through the logical graph before opening a source.
    # Stored-field projections/aggregates do not require domain assessment DTOs.
    def field_demand(*, selection):
        demanded = {name: set(schemas[name]) for name in outputs}
        for operator in reversed(operators):
            needed = demanded.get(operator.name, set())
            if isinstance(operator, SetUnion):
                # DISTINCT compares the full logical tuple before any later projection.
                comparison_fields = (
                    schemas[operator.name] if operator.distinct else needed
                )
                for source in operator.sources:
                    demanded.setdefault(source, set()).update(comparison_fields)
            elif isinstance(operator, Analytic):
                derived = {f.name for f in operator.functions}
                demanded.setdefault(operator.source, set()).update(
                    (set(needed) - derived)
                    | set(operator.partition_by)
                    | {o.field for o in operator.order_by}
                    | {f.field for f in operator.functions if f.field}
                )
            elif isinstance(operator, Metric):
                for operand in operator.bound.operands.values():
                    demanded.setdefault(operand.source, set()).add(operand.field)
            elif isinstance(operator, Join):
                if selection or operator.how in {"semi", "anti"}:
                    demanded.setdefault(operator.left, set()).update(operator.on)
                    demanded.setdefault(operator.right, set()).update(
                        operator.on.values()
                    )
                for prefix, source in (
                    ("left.", operator.left),
                    ("right.", operator.right),
                ):
                    demanded.setdefault(source, set()).update(
                        f.removeprefix(prefix) for f in needed if f.startswith(prefix)
                    )
            else:
                fields = (
                    set(operator.group_by)
                    | {a.field for a in operator.aggregates if a.field}
                    if operator.group_by or operator.aggregates
                    else set(needed)
                )
                if selection:
                    fields.update(f for p in operator.where for f in p.fields)
                if selection and not (operator.group_by or operator.aggregates):
                    fields.update(o.field for o in operator.order_by)
                for derive in reversed(operator.derive):
                    fields.discard(derive.name)
                    fields.update(
                        derive.fields
                        if isinstance(derive, ColumnExpression)
                        else (derive.field,)
                    )
                    if isinstance(derive, CurrencyConversion):
                        demanded.setdefault(derive.rates, set()).update(
                            ("rate", "base_currency", "quote_currency")
                        )
                demanded.setdefault(operator.source, set()).update(fields)
        return demanded

    demanded = field_demand(selection=True)
    evidence_fields = field_demand(selection=False)
    operators = [
        operator.model_copy(
            update={
                "columns": [
                    name
                    for name in operator.columns
                    if name in demanded.get(operator.name, ())
                ]
            }
        )
        if isinstance(operator, View)
        and operator.name not in outputs
        and operator.columns is not None
        else operator
        for operator in operators
    ]
    # Captured inputs need the same type coordinates as database reads. Keep
    # this demand separate from the public schema and the immutable result.
    for demand in (demanded, evidence_fields):
        for name, fields in demand.items():
            for field_name in tuple(fields):
                shape = scoped_field(name, name, schemas[name], field_name)
                schemas[name].setdefault(field_name, shape)
                fields.update(
                    shape[key]
                    for key in ("unit_field", "currency_field", "per_unit_field")
                    if key in shape and shape[key] in schemas[name]
                )
    for name, read in reads.items():
        fields = demanded.get(name, set()) | {f for p in read.where for f in p.fields}
        for field_name in tuple(fields):
            shape = scoped_field(name, name, schemas[name], field_name)
            schemas[name].setdefault(field_name, shape)
            fields.update(
                shape[key]
                for key in ("unit_field", "currency_field", "per_unit_field")
                if key in shape
            )
        reads[name] = replace(read, fields=frozenset(fields))
    from vestry.canonical_json import canonical_json_bytes

    # Decide the row set before sharing physical reads. A bounded sample can
    # have different valuation and evidence requirements from a full count.
    for index, view in enumerate(operators):
        if not isinstance(view, View) or view.limit is None:
            continue
        read = reads.get(view.source)
        if (
            read is None
            or view.source in outputs
            or consumers[view.source] != [view.name]
            or not isinstance(read.relation.execute, DatabaseReader)
            or not read.relation.execute.limit_keys
            or read.relation.execute.source_kind(read.parameters, read.fields)
            != "relation"
            or any(predicate not in read.where for predicate in view.where)
            or view.order_by
            or view.aggregates
            or view.group_by
            or view.having
            or view.derive
        ):
            continue
        reads[view.source] = replace(read, limit=view.limit)
        operators[index] = view.model_copy(update={"limit": None})

    selections_by_source = {}
    for name, read in reads.items():
        source = (
            read.relation.producer,
            canonical_json_bytes(read.parameters.model_dump(mode="json")),
        )
        predicates = canonical_json_bytes(
            [p.model_dump(mode="json") for p in read.where]
        )
        selections_by_source.setdefault((source, read.limit, predicates), []).append(
            name
        )

    native_groups = {}
    native = set()
    for (source, limit, predicates), names in selections_by_source.items():
        fields = frozenset().union(*(reads[name].fields for name in names))
        for name in names:
            read = reads[name] = replace(reads[name], fields=fields)
            if read.relation.execution == "relation" or (
                isinstance(read.relation.execute, DatabaseReader)
                and read.relation.execute.source_kind(read.parameters, fields)
                == "relation"
            ):
                native.add(name)
                # Unbounded aliases can share their common predicate and apply
                # residual filters above it. Filtering after LIMIT changes members.
                key = (source, limit, predicates if limit is not None else None)
                native_groups.setdefault(key, []).append(name)

    for names in native_groups.values():
        if len(names) == 1:
            continue
        fields = frozenset().union(*(reads[name].fields for name in names))
        common_where = tuple(
            p
            for p in reads[names[0]].where
            if all(p in reads[name].where for name in names[1:])
        )
        for name in names:
            reads[name] = replace(reads[name], where=common_where, fields=fields)

    for index, (name, pushed) in selections.items():
        applied = reads[name].where if name in native else pushed
        operator = operators[index]
        operators[index] = operator.model_copy(
            update={"where": [p for p in operator.where if p not in applied]}
        )
    return Plan(
        tuple(reads.values()),
        tuple(operators),
        logical_views,
        {
            name: filtered_columns(schema, reads[name].where)
            if name in reads
            else schema
            for name, schema in schemas.items()
            if name in required
        },
        outputs,
        detail_exports,
        frozenset(
            source for operator in operators for source in dependencies[operator.name]
        ),
        {name: frozenset(fields) for name, fields in demanded.items()},
        {name: frozenset(fields) for name, fields in evidence_fields.items()},
    )
