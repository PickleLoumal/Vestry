"""Set and ordered analysis in the existing PostgreSQL graph.

Ibis owns SQL compilation. Immediate memberships feed the canonical aggregate
binder or preserve the original field identity; there is no Python calculator.
"""

from uuid import uuid4

import ibis
from ibis.expr import datatypes as dt

from vestry.postgres_decimal import decimal_quotient
from vestry.vql.contracts import SetUnion
from vestry.vql.native_plan import InputRelation, Node, row_identity
from vestry.vql.quantity_types import derived_shape, union_columns
from vestry.vql.results import combined_result_status


def compile_union(plan, operation, public_fields):
    nodes = [plan.nodes[source] for source in operation.sources]
    names = [name for name in public_fields if name in nodes[0].fields]
    schemas = [{name: node.schema[name] for name in names} for node in nodes]
    # An empty input contributes its declared fields, but no observed quantity
    # coordinates. Preserve the guarantees of the branches which can emit rows.
    inhabited = [
        schema
        for node, schema in zip(nodes, schemas, strict=True)
        if node.row_count != 0
    ]
    published, varying = union_columns(inhabited or schemas)
    schema = {field: dict(shape) for field, shape in published.items()}
    fields = {name: f"u{index}" for index, name in enumerate(schema)}
    coordinates = {}
    for field, coordinate in varying:
        hidden = f"__union_{coordinate}_{len(coordinates)}"
        while hidden in fields:
            hidden += "_"
        fields[hidden] = f"u{len(fields)}"
        coordinates[hidden] = field, coordinate
        schema[field][coordinate + "_field"] = hidden
        if coordinate == "per_unit":
            units = {
                unit
                for branch in schemas
                for unit in branch[field].get("per_unit_values", {}).values()
            }
            units.update(
                branch[field][coordinate]
                for branch in schemas
                if branch[field].get(coordinate)
            )
            schema[field]["per_unit_values"] = {unit: unit for unit in units}
    widen = set()
    for field in published:
        dtypes = {node.values[node.fields[field]].type() for node in nodes}
        if len(dtypes) > 1 and all(dtype.is_numeric() for dtype in dtypes):
            widen.add(field)
    branches = []
    parents = {}
    for index, (name, node) in enumerate(zip(operation.sources, nodes, strict=True)):
        table = node.values
        projection = {}
        for field in published:
            value = table[node.fields[field]]
            projection[fields[field]] = (
                value.cast(dt.decimal) if field in widen else value
            )
        for hidden, (field, coordinate) in coordinates.items():
            shape = node.schema[field]
            if coordinate + "_field" in shape:
                value = table[node.fields[shape[coordinate + "_field"]]]
                if mapping := shape.get(coordinate + "_values"):
                    value = value.substitute(mapping)
            else:
                value = ibis.literal(shape.get(coordinate), type="string")
            projection[fields[hidden]] = value
        if not operation.distinct:
            result_row = row_identity([ibis.literal(str(index)), table["__row"]])
        else:
            result_row = row_identity(list(projection.values()))
        branch = table.select(
            **projection,
            **({"__row": result_row} if not operation.distinct else {}),
        )
        members = table.mutate(__result_row=result_row)
        parents.setdefault(name, []).append(
            InputRelation({c: c for c in table.columns}, members, "__result_row")
        )
        branches.append(branch)
    values = ibis.union(*branches, distinct=operation.distinct)
    if operation.distinct:
        values = values.mutate(__row=row_identity([values[c] for c in fields.values()]))
    plan.nodes[operation.name] = Node(
        values=values,
        fields=fields,
        parents=parents,
        schema=schema,
        type_sources=dict.fromkeys(coordinates),
        analysis={"columns": published},
        scope={"operation": "union", "distinct": operation.distinct},
        unique_keys=(frozenset(fields),) if operation.distinct else (),
        operation=operation,
    )
    return plan.nodes[operation.name]


def compile_window(plan, operation):
    from vestry.vql.window_proof import REDUCTIONS, compile_states

    source = plan.nodes[operation.source]
    base = source.values
    prefix = f"__analytic_{len(plan.nodes)}"
    partition = [base[source.fields[f]] for f in operation.partition_by]
    order = [
        base[source.fields[o.field]].desc(nulls_first=False)
        if o.descending
        else base[source.fields[o.field]].asc(nulls_first=False)
        for o in operation.order_by
    ]
    position, rank, dense, size = (
        prefix + suffix for suffix in ("_pos", "_rank", "_dense", "_size")
    )
    table = base.mutate(
        **{
            position: ibis.row_number().over(
                group_by=partition, order_by=[*order, base["__row"]]
            ),
            rank: ibis.rank().over(group_by=partition, order_by=order) + 1,
            dense: ibis.dense_rank().over(group_by=partition, order_by=order) + 1,
            size: base.count().over(group_by=partition),
        }
    )
    partition = [table[source.fields[f]] for f in operation.partition_by]
    table, analysis, state_columns = compile_states(
        table, operation, source.fields, partition, position, prefix
    )
    partition = [table[source.fields[f]] for f in operation.partition_by]
    ordered = ibis.window(group_by=partition, order_by=table[position])
    frame = ibis.window(
        group_by=partition, order_by=table[position], rows=operation.rows
    )
    fields, schema, expressions = dict(source.fields), dict(source.schema), {}
    for index, function in enumerate(operation.functions):
        column = prefix + f"_f{index}"
        operand = table[source.fields[function.field]] if function.field else None
        if function.op in {"rank", "dense_rank", "row_number"}:
            value = table[
                {"rank": rank, "dense_rank": dense, "row_number": position}[function.op]
            ]
            if function.op == "row_number":
                value = value + 1
            shape = {"type": "quantity", "unit": "count"}
        elif function.op in {"lag", "lead"}:
            value = getattr(operand, function.op)(function.offset).over(ordered)
            shape = dict(schema[function.field])
        elif function.op in {"first", "last"}:
            value = getattr(operand, function.op)(include_null=True).over(frame)
            shape = dict(schema[function.field])
        else:
            keys = analysis["functions"][function.name]
            value = table[state_columns[keys[0] + "_f"]]
            if function.op == "mean":
                value = decimal_quotient(value, table[state_columns[keys[1] + "_f"]])
            shape = (
                {"type": "quantity", "unit": "count"}
                if function.op == "count"
                else dict(schema[function.field])
            )
        # A selected/reduced value owns its members' coordinates. Retaining
        # the current row's currency/cadence would corrupt a later conversion.
        for coordinate in ("unit", "currency", "per_unit"):
            key = coordinate + "_field"
            if key not in shape:
                continue
            source_coordinate = table[source.fields[shape[key]]]
            if function.op in {"lag", "lead"}:
                coordinate_value = getattr(source_coordinate, function.op)(
                    function.offset
                ).over(ordered)
            elif function.op in {"first", "last"}:
                coordinate_value = getattr(source_coordinate, function.op)(
                    include_null=True
                ).over(frame)
            else:
                coordinate_value = source_coordinate.min(where=operand.notnull()).over(
                    frame
                )
            hidden = column + "_" + coordinate
            fields[hidden] = hidden
            expressions[hidden] = coordinate_value
            shape[key] = hidden
        fields[function.name], schema[function.name], expressions[column] = (
            column,
            derived_shape(shape, function.name),
            value,
        )
    values = table.mutate(**expressions)
    member = table.view()
    same_partition = [
        values[source.fields[f]].identical_to(member[source.fields[f]])
        for f in operation.partition_by
    ]
    memberships, shared = {}, {}
    for function in operation.functions:
        if function.op not in {"lag", "lead", "first", "last"}:
            continue
        kind = (
            (function.op, function.offset)
            if function.op in {"lag", "lead"}
            else (function.op,)
        )
        if kind not in shared:
            if function.op in {"lag", "lead"}:
                condition = member[position] == values[position] + (
                    function.offset if function.op == "lead" else -function.offset
                )
            else:
                start, end = operation.rows
                left = (
                    ibis.greatest(values[position] + start, 0)
                    if start is not None
                    else ibis.literal(0)
                )
                right = (
                    ibis.least(values[position] + end, values[size] - 1)
                    if end is not None
                    else values[size] - 1
                )
                condition = (left <= right) & (
                    member[position] == (left if function.op == "first" else right)
                )
            joined = values.join(member, [*same_partition, condition], how="inner")
            records = joined.select(
                __result_row=values["__row"],
                **{c: member[c] for c in source.values.columns},
            )
            shared[kind] = InputRelation(
                {c: c for c in source.values.columns}, records, "__result_row"
            )
        memberships[function.name] = shared[kind]
    parents = [InputRelation({c: c for c in source.values.columns}), *shared.values()]
    context_streams = {}
    selection = tuple(source.fields[f] for f in operation.partition_by)
    records = table.mutate(
        __result_row=table["__row"], **{prefix + "_partition": row_identity(partition)}
    )
    context_columns = {
        "__row": "__row",
        "position": position,
        "size": size,
        "partition": prefix + "_partition",
    }
    if any(f.op in {"rank", "dense_rank", "row_number"} for f in operation.functions):
        parents.append(
            InputRelation(
                {c: c for c in source.values.columns},
                records,
                "__result_row",
                selection,
            )
        )
        context_streams["positions"] = InputRelation(
            {**context_columns, "rank": rank, "dense_rank": dense},
            records,
            "__result_row",
            selection,
        )
    if any(f.op in REDUCTIONS for f in operation.functions):
        parents.append(
            InputRelation(
                {c: c for c in source.values.columns},
                records,
                "__result_row",
                selection,
                position,
                operation.rows,
            )
        )
        context_streams["statistics"] = InputRelation(
            {**context_columns, **state_columns},
            records,
            "__result_row",
            selection,
            position,
            operation.rows,
        )
    plan.nodes[operation.name] = Node(
        values=values,
        fields=fields,
        schema=schema,
        parents={operation.source: parents},
        memberships=memberships,
        context_streams=context_streams,
        analysis=analysis,
        operation=operation,
        scope=dict(source.scope),
        unique_keys=source.unique_keys,
        row_count=source.row_count,
        order_column=position,
        quantity_parameters={
            field: identity
            for field, identity in source.quantity_parameters.items()
            if field in fields
        },
    )
    return plan.nodes[operation.name]


def _null(observations, output, name, field):
    from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
    from vestry.attribution.tool_evidence import EvidenceObservation

    records = output.setdefault("derived", {}).setdefault(name, [])
    locator = f"derived.{name}.{len(records)}.{field}"
    records.append({field: None})
    observations[locator] = EvidenceObservation(
        source="calc",
        kind="observation",
        label=field,
        locator=locator,
        display_value="null",
        literal=CanonicalLiteral(
            datatype="null",
            lexical_value="null",
            semantic_key=LiteralSemanticKey(field_id=field, entity_id=name),
        ),
    )
    return locator


def _union_scope(inputs, result_id, ledger_id, distinct):
    """Record selection topology as a flat DAG, never a tree of parent payloads."""
    nodes, sources = {}, []
    structural = {"scope_kind", "ledger_id", "nodes", "result"}
    for item in inputs:
        scope = item["scope"]
        source = item["result_id"]
        if scope.get("scope_kind") == "set_composition":
            nodes.update(scope["nodes"])
            source = scope["result"]
            if selected := {k: v for k, v in scope.items() if k not in structural}:
                source = item["result_id"]
                nodes[source] = {
                    "operation": "selection",
                    "source": scope["result"],
                    **selected,
                }
        else:
            nodes.setdefault(source, {"operation": "source", "scope": scope})
        sources.append(source)
    nodes[result_id] = {"operation": "union", "distinct": distinct, "sources": sources}
    return {
        "scope_kind": "set_composition",
        "ledger_id": ledger_id,
        "nodes": nodes,
        "result": result_id,
    }


def _union_row(key, members, fields, name, observations, output):
    """A duplicate value has one row and all of its independent witnesses."""
    from vestry.attribution.contracts import (
        DistinctValueDerivationDraft,
        EvidenceDerivationInput,
        LiteralSemanticKey,
    )
    from vestry.attribution.semantic_context import (
        aggregate_context,
        derivation_origin,
        distinct_measure,
    )
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.vql.results import scalar_value

    if len(members) == 1:
        return {"key": key, "cells": dict(members[0]["cells"])}
    cells = {}
    for field in fields:
        if any(field not in row["cells"] for row in members):
            continue
        paths = sorted({row["cells"][field] for row in members})
        if len(paths) == 1:
            cells[field] = paths[0]
            continue
        inputs = [observations[path] for path in paths]
        representative = inputs[0]
        values = output.setdefault("derived", {}).setdefault(name, [])
        locator = f"derived.{name}.{len(values)}.value"
        literal = representative.literal
        if literal is not None:
            literal = literal.model_copy(
                update={
                    "semantic_key": LiteralSemanticKey(
                        field_id=field, entity_id=locator
                    )
                }
            )
        observation = EvidenceObservation(
            source="calc",
            source_authority="current_run_derivation",
            locator=locator,
            label=fields[field].get("label", field),
            display_value=representative.display_value,
            allowed_display_quantums=representative.allowed_display_quantums,
            numeric_value=representative.numeric_value,
            literal=literal,
            structured=representative.structured,
            unit=representative.unit,
            currency=representative.currency,
            per_unit=representative.per_unit,
            measure=distinct_measure(item.measure for item in inputs),
            temporal_scope=representative.temporal_scope
            if all(
                item.temporal_scope == representative.temporal_scope for item in inputs
            )
            else None,
            entity_scope=representative.entity_scope
            if all(item.entity_scope == representative.entity_scope for item in inputs)
            else None,
            metric_id=field,
            aggregation="distinct",
            derivation=DistinctValueDerivationDraft(
                inputs=tuple(EvidenceDerivationInput(locator=path) for path in paths)
            ),
            **derivation_origin(inputs),
            metadata=aggregate_context(inputs),
        )
        observations[locator] = observation
        values.append(
            {
                "value": scalar_value(
                    observation.model_dump(
                        mode="json",
                        include={
                            "numeric_value",
                            "structured",
                            "literal",
                            "display_value",
                        },
                        exclude_none=True,
                    )
                )
            }
        )
        cells[field] = locator
    return {"key": key, "cells": cells}


def bind_set_analysis(
    operation,
    items,
    coordinates,
    records,
    streams,
    observations,
    output,
    schema,
    columns,
    analysis,
):
    if isinstance(operation, SetUnion):
        members = {}
        for source in dict.fromkeys(operation.sources):
            for edge in streams[f"edges_{operation.name}_{source}"]:
                members.setdefault(edge["result_row"], []).append(
                    coordinates[source][edge["input_row"]]
                )
        inputs = [items[name] for name in operation.sources]
        ledgers = {item["scope"].get("ledger_id") for item in inputs} - {None}
        if len(ledgers) > 1:
            raise ValueError("Union sources belong to different ledgers")
        result_id = uuid4().hex
        return {
            **inputs[0],
            "columns": analysis["columns"],
            "result_id": result_id,
            "rows": [
                _union_row(
                    row["__row"],
                    members[row["__row"]],
                    analysis["columns"],
                    operation.name,
                    observations,
                    output,
                )
                for row in records
            ],
            "source_paths": list(
                dict.fromkeys(path for item in inputs for path in item["source_paths"])
            ),
            "scope": _union_scope(
                inputs, result_id, next(iter(ledgers), None), operation.distinct
            ),
            "grain": [],
            "meaning": "SQL set union" if operation.distinct else "SQL multiset union",
            **combined_result_status(*inputs, has_data=bool(records)),
        }
    source = items[operation.source]
    source_coordinates = coordinates[operation.source]
    rows = [
        {"key": row["__row"], "cells": dict(source_coordinates[row["__row"]]["cells"])}
        for row in records
    ]
    definitions = operation.model_dump(mode="json", exclude={"name", "source"})
    selected = {**source, "scope": {**source["scope"], "window": definitions}}
    position_scopes = {}
    position_rows = {}
    for record in streams.get(f"context_{operation.name}_positions", []):
        position_rows.setdefault(record["partition"], {})[record["__row"]] = record
    for partition, group in position_rows.items():
        from vestry.attribution.scope import scope_fingerprint

        ordered = sorted(group.values(), key=lambda row: row["position"])
        scopes = output.setdefault("derived_scopes", {}).setdefault(operation.name, [])
        locator = f"derived_scopes.{operation.name}.{len(scopes)}"
        scope = {**selected["scope"], "partition_key": partition}
        identity = scope_fingerprint(scope)
        scopes.append(
            {
                "scope_payload": scope,
                "scope_fingerprint": identity,
                "ordered_keys": [
                    source_coordinates[r["__row"]]["key"] for r in ordered
                ],
                "peer_keys": [
                    source_coordinates[r["__row"]]["key"]
                    for r in ordered
                    if r["position"] == r["rank"] - 1
                ],
            }
        )
        for row in ordered:
            position_scopes[row["__row"]] = (locator, scope, identity)
    from vestry.vql.window_proof import REDUCTIONS, WindowProof

    statistics = WindowProof(
        operation,
        selected,
        source_coordinates,
        streams.get(f"context_{operation.name}_statistics", []),
        observations,
        output,
        analysis,
    )
    for function in operation.functions:
        if function.op in {"rank", "dense_rank", "row_number"}:
            from decimal import Decimal

            from vestry.attribution.tool_evidence import EvidenceObservation

            values = output.setdefault("derived", {}).setdefault(operation.name, [])
            for row, record in zip(rows, records, strict=True):
                value = int(record[columns[function.name]])
                source_locator, scope, identity = position_scopes[row["key"]]
                locator = f"derived.{operation.name}.{len(values)}.{function.name}"
                values.append({function.name: str(value)})
                observations[locator] = EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label=function.name,
                    locator=locator,
                    numeric_value=Decimal(value),
                    unit="count",
                    measure="ordered_positions",
                    display_value=str(value),
                    calculation_method=function.op,
                    metadata={
                        "scope_payload": scope,
                        "scope_fingerprint": identity,
                        "source_scope_locator": source_locator,
                        "count_source_locator": source_locator
                        + (
                            ".peer_keys"
                            if function.op == "dense_rank"
                            else ".ordered_keys"
                        ),
                        "count_source_aggregation": "positions",
                        "count_source_range": [0, value],
                        "operation": "count",
                        "selection_kind": "ordered_window",
                    },
                )
                row["cells"][function.name] = locator
            continue
        if function.op in {"lag", "lead", "first", "last"}:
            members = {}
            for edge in streams[f"members_{operation.name}_{function.name}"]:
                members.setdefault(edge["result_row"], []).append(
                    source_coordinates[edge["input_row"]]
                )
            for row in rows:
                selection = members.get(row["key"], [])
                row["cells"][function.name] = (
                    selection[0]["cells"][function.field]
                    if selection
                    else _null(observations, output, operation.name, function.name)
                )
            continue
        if function.op in REDUCTIONS:
            for row, record in zip(rows, records, strict=True):
                row["cells"][function.name] = statistics.bind(
                    function, record, record[columns[function.name]]
                ) or _null(observations, output, operation.name, function.name)

    return {
        **selected,
        "result_id": uuid4().hex,
        "rows": rows,
        "columns": schema,
        "default_columns": list(schema),
        "meaning": "Ordered per-partition analysis over the declared SQL ROWS frame.",
    }
