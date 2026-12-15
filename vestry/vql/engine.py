"""Execute a domain plan once; preserve source coordinates through every view."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from functools import partial
from graphlib import TopologicalSorter
from uuid import uuid4

from pydantic_core import to_jsonable_python

from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceDerivationInput,
    LiteralSemanticKey,
)
from vestry.attribution.scope import (
    canonical_scope_payload,
    inherited_source_scope,
    scope_fingerprint,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    VerifiableDerivationObservation,
)
from vestry.canonical_json import canonical_json_bytes
from vestry.quantities.display import format_currency
from vestry.quantities.semantic_context import aggregate_context, derivation_origin
from vestry.query_session import query_session_scope, read_source, remember_results
from vestry.vql import VQL_DECIMAL_PRECISION, VqlQueryError
from vestry.vql.catalog import Catalog, qualified_columns
from vestry.vql.contracts import (
    Analytic,
    CurrencyConversion,
    Join,
    Metric,
    Program,
    SetUnion,
    TextSimilarity,
    View,
)
from vestry.vql.native_plan import NativePlan, NativeSource, text_match_scopes
from vestry.vql.planner import PreparedQuery, compile_plan, operator_references
from vestry.vql.results import (
    CapturedSource,
    ObservationMap,
    bind_view_scope,
    combined_result_status,
    project_view_columns,
    reuse_results,
    seal_result,
)
from vestry.vql.sources import DatabaseReader
from vestry.vql.value_bindings import cell_value, column_dtype


class DomainQueryEngine:
    def __init__(
        self,
        catalog: Catalog,
        *,
        session_scope,
        read_context=lambda _reads: nullcontext(),
    ):
        self.catalog = catalog
        self.session_scope = session_scope
        self.read_context = read_context

    def prepare(self, plan: Program, *, reused=None, evidence_bindings=None):
        reused = reused or {}
        compiled = compile_plan(plan, self.catalog, reused)
        return PreparedQuery(plan, compiled, reused, evidence_bindings or {})

    async def execute(self, arguments):
        return await self.execute_prepared(
            self.prepare(Program.model_validate(arguments))
        )

    async def execute_prepared(self, prepared):
        if prepared.revised_source is not None:
            # A revision has one already-resolved input. No database or live read,
            # and no cache identity shared with the equivalent fresh parameters.
            read = prepared.plan.reads[0]
            parameters, key = self._read_arguments(read)
            captured = CapturedSource.capture(
                read.relation, parameters, prepared.revised_source
            )
            if any(
                self._read_arguments(other)[1] != key for other in prepared.plan.reads
            ):
                raise ValueError(
                    "All revision views must share the same captured basis"
                )
            bundle = await self._execute_prepared(prepared, {key: (captured, True)})
            return remember_results(bundle)
        # Source captures and completed programs share the run-owned read
        # lifetime. Repeating a program retains its calculation and field IDs;
        # it must not rematerialize an identical aggregate with a new identity.
        identity = (
            "program",
            canonical_json_bytes(
                {
                    "program": prepared.program.model_dump(mode="json"),
                    "reads": [
                        {
                            "producer": read.relation.producer,
                            "parameters": read.parameters.model_dump(mode="json"),
                            "where": [p.model_dump(mode="json") for p in read.where],
                        }
                        for read in prepared.plan.reads
                    ],
                    "reused": {
                        name: bundle["items"][source]["result_id"]
                        for name, (bundle, source) in prepared.reused.items()
                    },
                    "bindings": prepared.evidence_bindings,
                }
            ),
        )
        # External providers and rollback rehearsals own their effects. They
        # finish before the immutable database snapshot is opened and are not
        # memoized as pure ledger reads.
        preloaded = {}
        for read in prepared.plan.reads:
            if read.effect in {"external", "rehearsal"}:
                parameters, key = self._read_arguments(read)
                if key not in preloaded:
                    preloaded[key] = (
                        await self._capture(read, parameters),
                        False,
                    )
        with query_session_scope():
            async with self.read_context(prepared.plan.reads):
                if preloaded:
                    bundle, reused = (
                        await self._execute_prepared(prepared, preloaded),
                        False,
                    )
                else:
                    bundle, reused = await read_source(
                        identity, lambda: self._execute_prepared(prepared)
                    )
        if reused:
            bundle = {
                **bundle,
                "reads": {"executed": 0, "reused": sum(bundle["reads"].values())},
            }
        return remember_results(bundle)

    @staticmethod
    def _read_arguments(read):
        parameters = read.parameters.model_dump(mode="json")
        field_planned = isinstance(read.relation.execute, DatabaseReader)
        source_kind = (
            read.relation.execute.source_kind(read.parameters, read.fields)
            if field_planned
            else read.relation.execution
        )
        return parameters, (
            read.relation.producer,
            source_kind,
            read.limit,
            canonical_json_bytes(parameters),
            canonical_json_bytes([p.model_dump(mode="json") for p in read.where]),
            # A projected SQL source is a different executable relation. Full
            # domain-function captures still share their complete source DTO.
            tuple(sorted(read.relation.execute.projected_fields(read.fields)))
            if field_planned and source_kind == "relation"
            else (),
        )

    async def _execute_prepared(self, prepared, preloaded=None):
        plan, compiled, reused = prepared.program, prepared.plan, prepared.reused
        output = {
            "protocol": "vql/1",
            "sources": [],
            "items": {},
            "observations": [],
            "plan": plan.model_dump(mode="json"),
            "outputs": list(compiled.outputs),
        }
        observations: dict[str, EvidenceObservation] = ObservationMap()
        cache = {}
        items = output["items"]
        reuse_results(
            output,
            observations,
            {name: value for name, value in reused.items() if name in compiled.schemas},
            prepared.evidence_bindings,
            schemas=compiled.schemas,
        )
        capture_indices = {
            node["capture_id"]: index
            for index, node in enumerate(output["sources"])
            if "capture_id" in node
        }
        reads = dict(preloaded or {})
        read_arguments = []
        for prepared in compiled.reads:
            parameters, key = self._read_arguments(prepared)
            read_arguments.append((prepared, parameters, key))
        # One program owns one transaction/session. SQLAlchemy AsyncSession
        # must not be shared by concurrent database tasks.
        requests = {key: (read, parameters) for read, parameters, key in read_arguments}
        dependencies = {}
        for key, (read, _) in requests.items():
            projection = read.relation.projection_from
            source = (projection[0], *key[1:]) if projection else None
            dependencies[key] = (source,) if source in requests else ()
        for key in TopologicalSorter(dependencies).static_order():
            if key in reads:
                continue
            read, parameters = requests[key]
            if dependencies[key]:
                (source_key,) = dependencies[key]
                source, _ = reads[source_key]
                project = read.relation.projection_from[1]
                data = {
                    **project(source.node["data"], parameters),
                    "source_revision": source.node["revision"],
                }
                reads[key] = (
                    CapturedSource.capture(read.relation, parameters, data),
                    True,
                )
            else:
                reads[key] = await read_source(
                    key, partial(self._capture, read, parameters)
                )
        for prepared, _parameters, key in read_arguments:
            query, read = prepared.query, prepared.relation
            if isinstance(reads[key][0], NativeSource):
                continue
            if key not in cache:
                source, _reused = reads[key]
                if source.capture_id not in capture_indices:
                    capture_indices[source.capture_id] = len(output["sources"])
                    output["sources"].append(source.node)
                cache[key] = capture_indices[source.capture_id]
            source, _reused = reads[key]
            items[query.name] = source.bind(
                (read.domain, read.view),
                read,
                cache[key],
                observations,
                fields=prepared.fields,
            )

        output["reads"] = {
            "executed": sum(
                isinstance(result[0], NativeSource) or not result[1]
                for result in reads.values()
            ),
            "reused": sum(
                not isinstance(result[0], NativeSource) and result[1]
                for result in reads.values()
            ),
        }
        output["read_sources"] = list(cache.values())

        native_reads = [
            (read, reads[key][0])
            for read, _parameters, key in read_arguments
            if isinstance(reads[key][0], NativeSource)
        ]
        if not native_reads and all(
            isinstance(view, View) and view.is_projection for view in compiled.operators
        ):
            # Captured rows already have stable order, identities and evidence.
            # Project and slice them without uploading them to the database.
            for name in items.keys() & compiled.consumed:
                for field in compiled.fields[name]:
                    column_dtype(items[name]["columns"][field])
            for view in compiled.operators:
                item = bind_view_scope(
                    items[view.source], compiled.logical_views[view.name]
                )
                if view.limit is not None:
                    item["rows"] = item["rows"][: view.limit]
                items[view.name] = project_view_columns(
                    item, view, compiled.evidence_fields[view.name]
                )
        else:
            await self._execute_native(
                plan, compiled, native_reads, output, observations
            )

        return seal_result(output, observations)

    @staticmethod
    async def _capture(read, arguments):
        execute = read.relation.execute
        data = (
            await execute(
                read.parameters,
                source_name=f"{read.relation.domain}.{read.relation.view}",
                where=read.where,
                fields=read.fields,
                limit=read.limit,
            )
            if isinstance(execute, DatabaseReader)
            else await execute(read.parameters)
        )
        if isinstance(data, NativeSource):
            return data
        return CapturedSource.capture(read.relation, arguments, data)

    async def _execute_native(self, program, compiled, reads, output, observations):
        """Compose source SELECTs through relational consumers before capture.

        Financial expression evaluators consume completed relations. Their
        operands are the boundary of the SQL graph, alongside requested outputs;
        no complete source is materialized merely to filter or aggregate it.
        """
        native = NativePlan(
            match_scopes=text_match_scopes(compiled.operators, compiled.schemas)
        )
        sources = {read.query.name: source for read, source in reads}
        for name, source in sources.items():
            native.source(name, source, compiled.schemas[name])
        captured = dict(output["items"])
        for name, item in captured.items():
            native.captured_result(
                name, item, observations, fields=compiled.fields.get(name)
            )
        errors, unavailable = [], set()
        for operation in compiled.operators:
            if any(
                source in unavailable for _, source in operator_references(operation)
            ):
                unavailable.add(operation.name)
                continue
            if not isinstance(operation, (SetUnion, Analytic, Join, Metric)):
                for derivation in operation.derive:
                    if isinstance(derivation, CurrencyConversion):
                        async with self.session_scope() as session:
                            await native.currency_paths(derivation, session)
            try:
                if isinstance(operation, SetUnion):
                    native.union(operation, compiled.schemas[operation.name])
                elif isinstance(operation, Analytic):
                    native.analytic(operation)
                elif isinstance(operation, Join):
                    native.join(operation)
                elif isinstance(operation, Metric):
                    native.metric(operation)
                else:
                    scope = native.match_scopes.get(operation.name)
                    if scope is not None and scope.scores is None:
                        async with self.session_scope() as session:
                            scope.scores = await native.match_scores(scope, session)
                    native.view(operation)
            except ValueError as exc:
                # Independent nodes can still be compiled once. Descendants of
                # an invalid node have no inferred type; reporting them would
                # repeat the same cause. Nothing executes with a partial graph.
                errors.append(f"{operation.name}: {exc}")
                unavailable.add(operation.name)
        if errors:
            raise VqlQueryError("VQL compilation errors:\n" + "\n".join(errors))
        prepared = PreparedQuery(
            program, replace(compiled, reads=tuple(read for read, _ in reads)), {}, {}
        )
        async with self.session_scope() as session:
            streams = await native.execute(session, compiled.outputs)
        await native.bind(
            engine=self,
            prepared=prepared,
            sources=sources,
            streams=streams,
            output=output,
            observations=observations,
            captured=captured,
        )

    def _join(self, join, items, pairs):
        left, right = items[join.left], items[join.right]
        left_ledger = left["scope"].get("ledger_id")
        right_ledger = right["scope"].get("ledger_id")
        if left_ledger and right_ledger and left_ledger != right_ledger:
            raise ValueError("Join sources belong to different ledgers")

        rows = []
        for row, match in pairs:
            cells = {"left." + f: p for f, p in row["cells"].items()}
            cells.update(
                {"right." + f: p for f, p in match["cells"].items()} if match else {}
            )
            rows.append(
                {
                    "key": canonical_json_bytes(
                        [row["key"], match["key"] if match else None]
                    ).decode("utf-8"),
                    "cells": cells,
                }
            )
        return {
            "rows": rows,
            "source_paths": list(
                dict.fromkeys([*left["source_paths"], *right["source_paths"]])
            ),
            "columns": {
                **qualified_columns(left["columns"], "left."),
                **(
                    qualified_columns(right["columns"], "right.")
                    if join.how not in {"semi", "anti"}
                    else {}
                ),
            },
            "default_columns": [
                *("left." + field for field in left["columns"]),
                *(
                    ("right." + field for field in right["columns"])
                    if join.how not in {"semi", "anti"}
                    else ()
                ),
            ],
            "grain": [join.cardinality],
            "meaning": "Explicit key join",
            **combined_result_status(left, right, has_data=bool(rows)),
            "scope": {
                "ledger_id": left_ledger or right_ledger,
                "left": left["scope"],
                "right": right["scope"],
                "join": join.model_dump(exclude={"name", "left", "right"}),
            },
        }

    def _bind_unary(self, view_name, operation, source, observations, output, computed):
        """Bind a scalar result to its source cell and exact replay recipe."""
        from vestry.attribution.contracts import (
            DateBucketDerivationDraft,
            TextSimilarityDerivationDraft,
        )

        rows = [{**row, "cells": dict(row["cells"])} for row in source["rows"]]
        values = output.setdefault("derived", {}).setdefault(view_name, [])
        output.setdefault("derived_scopes", {})
        matching = isinstance(operation, TextSimilarity)
        schema = (
            {"type": "quantity", "unit": "ratio"}
            if matching
            else {"type": "string", "format": "date"}
        )
        for row, result in zip(rows, computed, strict=True):
            input_path = row["cells"].get(operation.field)
            if input_path is None:
                continue
            locator = f"derived.{view_name}.{len(values)}.{operation.name}"
            lexical = (
                result.isoformat()
                if hasattr(result, "isoformat")
                else str(result)
                if result is not None
                else "null"
            )
            values.append({operation.name: lexical if result is not None else None})
            inputs = (EvidenceDerivationInput(locator=input_path),)
            observations[locator] = EvidenceObservation(
                source="calc",
                kind="derived",
                label=operation.name,
                source_authority="current_run_derivation",
                locator=locator,
                display_value=lexical,
                numeric_value=result if matching else None,
                unit="ratio" if matching else None,
                literal=CanonicalLiteral(
                    lexical_value=lexical,
                    datatype="null" if result is None else "date",
                    semantic_key=LiteralSemanticKey(
                        field_id=operation.name, entity_id=row["key"]
                    ),
                )
                if result is None or not matching
                else None,
                derivation=TextSimilarityDerivationDraft(
                    query=operation.query, inputs=inputs
                )
                if matching
                else DateBucketDerivationDraft(
                    unit=operation.unit, timezone=operation.timezone, inputs=inputs
                ),
                metadata=inherited_source_scope(observations[input_path].metadata),
            )
            row["cells"][operation.name] = locator
        return {
            **source,
            "rows": rows,
            "columns": {**source["columns"], operation.name: schema},
            "default_columns": [
                *(source.get("default_columns") or source["columns"]),
                operation.name,
            ],
        }

    def _aggregate(
        self, view, source, observations, output, groups, schema, type_sources, *, where
    ):
        calculation_id = output.setdefault("calculation_id", uuid4().hex)
        derived = output.setdefault("derived", {})
        values = derived.setdefault(view.name, [])
        scopes = output.setdefault("derived_scopes", {}).setdefault(view.name, [])
        rows = []
        columns = {}
        row_types = []
        for key, members, aggregates, bindings in groups:
            row_types.append(bindings)
            member_keys = [r["key"] for r in members]
            scope = canonical_scope_payload(
                to_jsonable_python(
                    {
                        **source["scope"],
                        "selection": {
                            "where": where,
                            "group_by": view.group_by,
                            "group_values": key,
                            "member_keys": member_keys,
                        },
                    }
                )
            )
            scope_hash = scope_fingerprint(scope)
            scope_locator = f"derived_scopes.{view.name}.{len(scopes)}"
            scope_record = {
                "scope_payload": scope,
                "scope_fingerprint": scope_hash,
                "count_members": {},
            }
            scopes.append(scope_record)
            metadata = {
                "scope_kind": "vql_aggregate",
                "scope_payload": scope,
                "scope_fingerprint": scope_hash,
                "source_scope_locator": scope_locator,
                "member_keys": member_keys,
                "selection_kind": "relation_aggregate",
                "member_count": len(member_keys),
            }
            cells = {
                f: members[0]["cells"][f]
                for f in view.group_by
                if f in members[0]["cells"]
            }
            values.append({})
            for agg in view.aggregates:
                label = schema[agg.name]["label"]
                locators = (
                    [
                        r["cells"][agg.field]
                        for r in members
                        if cell_value(r, agg.field, observations) is not None
                    ]
                    if agg.field
                    else []
                )
                inputs = [observations[p] for p in locators]
                locator = f"derived.{view.name}.{len(values) - 1}.{agg.name}"
                if agg.op == "count":
                    counted_keys = [
                        r["key"]
                        for r in members
                        if not agg.field
                        or cell_value(r, agg.field, observations) is not None
                    ]
                    scope_record["count_members"][agg.name] = counted_keys
                    value = Decimal(aggregates[agg.name])
                    observation = EvidenceObservation(
                        source="ledger",
                        kind="metric",
                        label=label,
                        display_value=str(value),
                        numeric_value=value,
                        unit="count",
                        measure="returned_records",
                        locator=locator,
                        metadata={
                            **metadata,
                            **aggregate_context(inputs, include_period=False),
                            **(
                                {"counted_relation": source["relation"]}
                                if "relation" in source
                                else {}
                            ),
                            "meaning": source["meaning"],
                            "operation": "count",
                            "count_source_locator": (
                                f"{scope_locator}.count_members.{agg.name}"
                            ),
                        },
                    )
                elif not inputs:
                    # PostgreSQL owns the aggregate's NULL, distinct from an
                    # absent field and from a measured financial zero.
                    value = None
                    observation = EvidenceObservation(
                        source="calc",
                        kind="observation",
                        label=label,
                        locator=locator,
                        display_value="null",
                        literal=CanonicalLiteral(
                            lexical_value="null",
                            datatype="null",
                            semantic_key=LiteralSemanticKey(
                                field_id=agg.name, entity_id=scope_hash
                            ),
                        ),
                        metadata={
                            **metadata,
                            "operation": agg.op,
                            "contributing_count": 0,
                        },
                    )
                elif agg.op in {"min", "max"} and all(o.literal for o in inputs):
                    from vestry.vql.aggregate_bindings import (
                        literal_extremum_observation,
                    )

                    observation = literal_extremum_observation(
                        operation=agg.op,
                        inputs=inputs,
                        value=aggregates[agg.name],
                        label=label,
                        locator=locator,
                        metadata=metadata,
                    )
                    value = observation.literal.lexical_value
                else:
                    value = Decimal(aggregates[agg.name])
                    if agg.op in {"min", "max", "median"}:
                        expression = (
                            (
                                f"{agg.op}("
                                + ",".join(f"x{i}" for i in range(len(inputs)))
                                + ")"
                            )
                            if len(inputs) > 1
                            else "x0"
                        )
                    else:
                        expression = (
                            "sum(" + ",".join(f"x{i}" for i in range(len(inputs))) + ")"
                        )
                    if agg.op == "mean":
                        expression = f"({expression}) / {len(inputs)}"
                    periods = {item.temporal_scope for item in inputs}
                    entities = {item.entity_scope for item in inputs}
                    period = next(iter(periods)) if len(periods) == 1 else None
                    entity = (
                        next(iter(entities))
                        if len(entities) == 1
                        else f"vql_group:{scope_hash}"
                    )
                    observation = EvidenceObservation(
                        **{
                            **{
                                key: bindings[agg.name].get(key)
                                for key in ("unit", "currency", "per_unit", "measure")
                            },
                            "allowed_display_quantums": inputs[
                                0
                            ].allowed_display_quantums,
                            "source": "calc",
                            "source_authority": "current_run_derivation",
                            "source_revision": f"{calculation_id}:{locator}",
                            "temporal_scope": period,
                            "period_id": period,
                            "entity_scope": entity,
                            "entity_id": entity,
                            "metric_id": agg.name,
                            "label": label,
                            "display_value": (
                                format_currency(
                                    value,
                                    bindings[agg.name].get("currency"),
                                    per_unit=bindings[agg.name].get("per_unit"),
                                    measure=bindings[agg.name].get("measure"),
                                )
                                if bindings[agg.name].get("currency")
                                else str(value)
                            ),
                            "numeric_value": value,
                            "locator": locator,
                            **derivation_origin(inputs),
                            "aggregation": agg.op,
                            "derivation": VerifiableDerivationObservation(
                                expression=expression,
                                precision=VQL_DECIMAL_PRECISION,
                                inputs=tuple(
                                    EvidenceDerivationInput(locator=p) for p in locators
                                ),
                            ),
                            "metadata": {
                                **metadata,
                                **aggregate_context(inputs),
                                "operation": agg.op,
                                "contributing_count": len(inputs),
                            },
                        }
                    )
                values[-1][agg.name] = str(value) if value is not None else None
                observations[locator] = observation
                cells[agg.name] = locator
                shape = (
                    bindings[agg.name]
                    if observation.literal
                    else {
                        "type": "quantity",
                        "unit": observation.unit,
                        "currency": observation.currency,
                        "per_unit": observation.per_unit,
                        "measure": observation.measure,
                    }
                )
                columns[agg.name] = (
                    {
                        key: value
                        for key, value in columns[agg.name].items()
                        if shape.get(key) == value
                    }
                    if agg.name in columns
                    else shape
                )
            rows.append({"key": scope_hash, "cells": cells})
        # Each data item owns its type coordinates even when projection/grouping
        # removes them from the displayed columns. Reuse follows these existing
        # source cells; no second metadata values or calculation are fabricated.
        columns = {
            field: {
                **schema[field],
                **columns.get(field, {}),
            }
            for field in (*view.group_by, *(a.name for a in view.aggregates))
        }
        for aggregate in view.aggregates:
            shape = columns[aggregate.name]
            for key in ("unit", "currency", "per_unit"):
                coordinate = shape.get(key + "_field")
                if coordinate is None:
                    continue
                if shape.get(key) is not None:
                    shape.pop(key + "_field")
                    shape.pop(key + "_values", None)
                    continue
                origin = type_sources.get(coordinate, coordinate)
                if origin is None:
                    # The varying type is owned by each quantity observation;
                    # its physical SQL parameter is not a domain result field.
                    shape.pop(key + "_field")
                    shape.pop(key + "_values", None)
                    continue
                columns[coordinate] = source["columns"][origin]
                for row, types, (_, members, _, _) in zip(
                    rows, row_types, groups, strict=True
                ):
                    value = types[aggregate.name].get(key)
                    mapping = shape.get(key + "_values", {})
                    for member in members:
                        raw = cell_value(member, origin, observations)
                        if value is not None and mapping.get(raw, raw) == value:
                            row["cells"][coordinate] = member["cells"][origin]
                            break
        return {
            **source,
            "rows": rows,
            "columns": columns,
            "default_columns": [*view.group_by, *(a.name for a in view.aggregates)],
            "grain": view.group_by,
            "meaning": (
                "Aggregates over the selected relation; scope owns filters and "
                "membership, and each column owns its units."
            ),
        }
