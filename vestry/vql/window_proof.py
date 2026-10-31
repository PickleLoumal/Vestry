"""Factor SQL window results into shared prefix/suffix derivation edges.

A fixed ROWS frame crosses at most two blocks of its own width. PostgreSQL
computes both block directions. Proofs compose those disjoint fragments rather
than copying every earlier member into every answer row. All arithmetic values
come from the same SQL graph; Python only binds their source dependencies.
"""

from decimal import Decimal
from itertools import groupby
from operator import itemgetter

import ibis

from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.column_expression import bind_column
from vestry.vql.metric_expression import ColumnExpression
from vestry.vql.quantity_types import expression_type, observation_quantity_shape
from vestry.vql.value_bindings import cell_value

REDUCTIONS = frozenset({"sum", "mean", "count", "min", "max"})


def compile_states(table, operation, fields, partition, position, prefix):
    start, end = operation.rows
    width = end - start + 1 if start is not None and end is not None else None
    groups = [*partition, *([table[position] // width] if width else [])]
    pre = ibis.window(group_by=groups, order_by=table[position], rows=(None, 0))
    suf = ibis.window(group_by=groups, order_by=table[position], rows=(0, None))
    frame = ibis.window(
        group_by=partition, order_by=table[position], rows=operation.rows
    )
    states, functions, sql, context = {}, {}, {}, {}
    for function in operation.functions:
        if function.op not in REDUCTIONS:
            continue
        keys = []
        for op in ("sum", "count") if function.op == "mean" else (function.op,):
            identity = (op, function.field)
            if identity not in states:
                key = f"s{len(states)}"
                operand = table[fields[function.field]] if function.field else table
                reduction = getattr(operand, op)()
                states[identity] = {"key": key, "op": op, "field": function.field}
                for suffix, window in (("p", pre), ("s", suf), ("f", frame)):
                    column = f"{prefix}_{key}_{suffix}"
                    sql[column] = reduction.over(window)
                    context[f"{key}_{suffix}"] = column
            keys.append(states[identity]["key"])
        functions[function.name] = keys
    return (
        table.mutate(**sql),
        {
            "states": {value["key"]: value for value in states.values()},
            "functions": functions,
            "width": width,
        },
        context,
    )


class WindowProof:
    def __init__(
        self, operation, source, coordinates, records, observations, output, analysis
    ):
        self.operation, self.source, self.coordinates = operation, source, coordinates
        self.observations, self.output, self.analysis = observations, output, analysis
        self.groups, self.positions, self.cache, self.frontiers = {}, {}, {}, {}
        for record in records:
            self.groups.setdefault(record["partition"], {})[record["position"]] = record
            self.positions[record["__row"]] = record
        width = analysis["width"]
        self.blocks = {
            partition: {
                block: list(members)
                for block, members in groupby(
                    sorted(group.values(), key=itemgetter("position")),
                    key=lambda record: record["position"] // width if width else 0,
                )
            }
            for partition, group in self.groups.items()
        }

    def compose(self, expression, paths, value, label):
        paths = [
            path
            for path in paths
            if not (
                self.observations[path].literal
                and self.observations[path].literal.datatype == "null"
            )
        ]
        if not paths:
            return None
        if len(paths) == 1 and expression != "x0/x1":
            return paths[0]
        if self.observations[paths[0]].literal:
            from vestry.vql.aggregate_bindings import literal_extremum_observation

            values = self.output.setdefault("derived", {}).setdefault(
                self.operation.name, []
            )
            locator = f"derived.{self.operation.name}.{len(values)}.{label}"
            observation = literal_extremum_observation(
                operation=expression.split("(", 1)[0],
                inputs=[self.observations[path] for path in paths],
                value=value,
                label=label,
                locator=locator,
                metadata=self.source["scope"],
            )
            values.append({label: observation.literal.lexical_value})
            self.observations[locator] = observation
            return locator
        fields = tuple(f"input{i}" for i in range(len(paths)))
        quantity = expression_type(
            expression,
            [observation_quantity_shape(self.observations[path]) for path in paths],
        )
        item = bind_column(
            ColumnExpression(name=label, expression=expression, fields=fields),
            {
                **self.source,
                "rows": [
                    {"key": label, "cells": dict(zip(fields, paths, strict=True))}
                ],
                "columns": {field: {"type": "quantity"} for field in fields},
                "default_columns": [],
            },
            self.observations,
            self.output,
            self.operation.name,
            [value],
            quantity,
            quantity.public_shape(),
        )
        return item["rows"][0]["cells"][label]

    def count(self, state, partition, block, direction, value):
        key = (state["key"], partition)
        if key not in self.frontiers:
            members, ranges = [], {}
            for index, records in self.blocks[partition].items():
                start = len(members)
                members.extend(
                    record
                    for record in records
                    if not state["field"]
                    or cell_value(
                        self.coordinates[record["__row"]],
                        state["field"],
                        self.observations,
                    )
                    is not None
                )
                ranges[index] = (start, len(members))
            scopes = self.output.setdefault("derived_scopes", {}).setdefault(
                self.operation.name, []
            )
            locator = f"derived_scopes.{self.operation.name}.{len(scopes)}"
            scope = {
                **self.source["scope"],
                "window": self.operation.model_dump(mode="json"),
                "partition_key": partition,
                "count_field": state["field"],
            }
            identity = scope_fingerprint(scope)
            scopes.append(
                {
                    "scope_payload": scope,
                    "scope_fingerprint": identity,
                    "ordered_keys": [
                        self.coordinates[r["__row"]]["key"] for r in members
                    ],
                }
            )
            self.frontiers[key] = locator, scope, identity, ranges
        owner, scope, identity, ranges = self.frontiers[key]
        start, stop = ranges[block]
        value = int(value)
        bounds = [start, start + value] if direction == "p" else [stop - value, stop]
        values = self.output.setdefault("derived", {}).setdefault(
            self.operation.name, []
        )
        locator = f"derived.{self.operation.name}.{len(values)}.count"
        values.append({"count": str(value)})
        self.observations[locator] = EvidenceObservation(
            source="ledger",
            kind="metric",
            label="Window count",
            locator=locator,
            numeric_value=Decimal(value),
            unit="count",
            measure="returned_records",
            display_value=str(value),
            metadata={
                "scope_payload": scope,
                "scope_fingerprint": identity,
                "source_scope_locator": owner,
                "count_source_locator": owner + ".ordered_keys",
                "count_source_aggregation": "positions",
                "count_source_range": bounds,
                "operation": "count",
                "selection_kind": "window_fragment",
            },
        )
        return locator

    def partial(self, key, partition, position, direction):
        state = self.analysis["states"][key]
        width = self.analysis["width"]
        block = position // width if width else 0
        identity = (key, partition, position, direction)
        if identity in self.cache:
            return self.cache[identity]
        group = self.groups[partition]
        if state["op"] == "count":
            path = self.count(
                state,
                partition,
                block,
                direction,
                group[position][f"{key}_{direction}"],
            )
            self.cache[identity] = path
            return path
        step = -1 if direction == "p" else 1
        pending, index = [], position
        while (
            index in group
            and (index // width if width else 0) == block
            and (key, partition, index, direction) not in self.cache
        ):
            pending.append(index)
            index += step
        previous = (
            self.cache.get((key, partition, index, direction))
            if (index // width if width else 0) == block
            else None
        )
        expression = "x0+x1" if state["op"] == "sum" else f"{state['op']}(x0,x1)"
        for index in reversed(pending):
            record = group[index]
            original = self.coordinates[record["__row"]]["cells"][state["field"]]
            paths = [path for path in (previous, original) if path is not None]
            previous = self.compose(
                expression, paths, record[f"{key}_{direction}"], key
            )
            self.cache[key, partition, index, direction] = previous
        return previous

    def bind(self, function, record, value):
        context = self.positions[record["__row"]]
        partition, index, size = (
            context["partition"],
            context["position"],
            context["size"],
        )
        start, end = self.operation.rows
        left = max(0, index + start) if start is not None else 0
        right = min(size - 1, index + end) if end is not None else size - 1
        if left > right:
            if function.op != "count":
                return None
            key = self.analysis["functions"][function.name][0]
            width = self.analysis["width"]
            return self.count(
                self.analysis["states"][key],
                partition,
                index // width if width else 0,
                "p",
                0,
            )
        width = self.analysis["width"]
        if start is None:
            fragments = [(right, "p")]
        elif end is None:
            fragments = [(left, "s")]
        elif left // width == right // width:
            fragments = [(right, "p")] if left % width == 0 else [(left, "s")]
        else:
            fragments = [(left, "s"), (right, "p")]
        combined = []
        for key in self.analysis["functions"][function.name]:
            state = self.analysis["states"][key]
            paths = [
                self.partial(key, partition, pos, direction)
                for pos, direction in fragments
            ]
            paths = [path for path in paths if path is not None]
            if not paths:
                return None
            expression = (
                f"{state['op']}(x0,x1)" if state["op"] in {"min", "max"} else "x0+x1"
            )
            combined.append(
                self.compose(
                    expression, paths, context[f"{key}_f"], function.name + "_" + key
                )
            )
        return (
            self.compose("x0/x1", combined, value, function.name)
            if function.op == "mean"
            else combined[0]
        )
