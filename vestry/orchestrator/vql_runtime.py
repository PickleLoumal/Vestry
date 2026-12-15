"""Run-owned VQL resolution for the coding runtime."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from graphlib import TopologicalSorter
from typing import get_args, get_origin
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from vestry.orchestrator.tool_contract import (
    PreparedToolArguments,
    ToolEvidenceSpec,
    ToolInputRepairError,
)
from vestry.query_session import read_source, result_in_session
from vestry.vql.contracts import Program, Query, ScenarioRevision, Selection
from vestry.vql.observation_storage import observation_records

_execution_context = ContextVar("vql_execution_context", default=None)


@contextmanager
def vql_execution_scope(context):
    token = _execution_context.set(context)
    try:
        yield
    finally:
        _execution_context.reset(token)


def current_vql_context():
    return _execution_context.get()


class CommittedResultError(RuntimeError):
    def __init__(self, bundle, cause):
        outputs = {
            name: bundle["items"][name]["result_id"] for name in bundle["outputs"]
        }
        self.details = {
            "committed": True,
            "result_ids": outputs,
            "publication_error": type(cause).__name__,
        }
        message = "Ledger write committed. Result publication failed."
        if outputs:
            message += (
                f" Recover the output with Program.reuse in this session: {outputs}"
            )
        super().__init__(message)


async def publish_vql_result(arguments, bundle, context):
    """Capture the native proof and assign field handles before returning to code."""
    from vestry.attribution.source_snapshot import ToolResultProofRef
    from vestry.vql.receipts import PublishedResult
    from vestry.vql.results import (
        bind_captured_evidence,
        result_observations,
    )

    async def publish():
        records = observation_records(bundle)
        captured = bind_captured_evidence(
            bundle, context.attribution_run.evidence_id_for_source, records=records
        )
        bindings = captured.get("evidence_bindings", {})
        dependencies = tuple(
            dict.fromkeys(
                ToolResultProofRef.from_evidence(
                    context.attribution_run.evidence_for_id(evidence_id)
                )
                for evidence_id in bindings.values()
            )
        )
        if records and all(
            observation["locator"] in bindings for observation in records
        ):
            return PublishedResult(
                bundle=captured,
                references={
                    path: context.attribution_run.handle_for_id(
                        identity
                    ).model_reference
                    for path, identity in bindings.items()
                },
                proof_refs=tuple(ref.model_dump(mode="json") for ref in dependencies),
            )
        captured = {
            **captured,
            "input_proofs": [ref.model_dump(mode="json") for ref in dependencies],
        }
        publication = await context.publish_result(
            tool_name="vql",
            call_id=f"{context.invocation.canonical_call_id}:vql:{uuid4().hex}",
            arguments=arguments,
            payload=captured,
            evidence=ToolEvidenceSpec(
                extractors=(
                    lambda payload: result_observations(payload, records=records),
                ),
                requires_evidence=True,
                is_empty_result=lambda value: not value["items"],
            ),
        )
        return PublishedResult(
            bundle=captured,
            references={
                path: handle.model_reference
                for path, handle in publication.handles.items()
            },
            proof_refs=(publication.proof.model_dump(mode="json"),),
        )

    try:
        result, _reused = await read_source(
            (
                "vql_publication",
                bundle.get("committed"),
                tuple(
                    (name, bundle["items"][name]["result_id"])
                    for name in bundle["outputs"]
                ),
            ),
            publish,
        )
        # Materialize the public receipt here, inside the same error boundary.
        if bundle.get("committed"):
            _ = result.receipt
    except Exception as exc:
        if bundle.get("committed"):
            raise CommittedResultError(bundle, exc) from exc
        raise
    return result


async def restore_vql_results(output, context):
    """Restore completed native results from their proofs; never repeat execution."""
    await restore_vql_proofs(
        (
            ref
            for result in output.get("ledger_results", ())
            for ref in result["proof_refs"]
        ),
        context,
    )


async def restore_vql_proofs(proof_refs, context):
    from vestry.attribution.source_snapshot import ToolResultProofRef
    from vestry.vql.results import result_observations

    references = tuple(
        dict.fromkeys(
            ToolResultProofRef.model_validate(reference) for reference in proof_refs
        )
    )
    snapshots = {}
    dependencies = {}
    pending = references
    while pending:
        for proof in await context.resolve_source_snapshots(pending):
            reference = ToolResultProofRef.from_snapshot(proof)
            snapshots[reference] = proof
            dependencies[reference] = tuple(
                ToolResultProofRef.model_validate(value)
                for value in proof.canonical_payload.get("input_proofs", ())
            )
        pending = tuple(
            dict.fromkeys(
                parent
                for parents in dependencies.values()
                for parent in parents
                if parent not in snapshots
            )
        )
    for reference in TopologicalSorter(dependencies).static_order():
        proof = snapshots[reference]
        await context.publish_result(
            tool_name="vql",
            call_id=proof.call_id,
            arguments=proof.canonical_arguments,
            payload=proof.canonical_payload,
            evidence=ToolEvidenceSpec(
                extractors=(result_observations,),
                requires_evidence=True,
                is_empty_result=lambda value: not value["items"],
            ),
            snapshot=proof,
        )


async def resolve_vql_result(result_id, context):
    """Resolve an immutable result for a composed query or native presentation."""
    from vestry.attribution.source_snapshot import ToolResultProofRef

    if captured := result_in_session(result_id):
        return captured, {}, None
    evidence = context.attribution_run.evidence_since(0)
    root = next(
        (
            item
            for item in evidence
            if item.metadata.get("vql_result", {}).get("presentation_id") == result_id
        ),
        None,
    )
    if root is None:
        raise ToolInputRepairError(f"Unknown owned VQL result_id {result_id!r}")
    proof_ref = ToolResultProofRef.from_evidence(root)

    async def load():
        return (await context.resolve_source_snapshots((proof_ref,)))[0]

    proof, _ = await read_source(("vql_proof", proof_ref), load)
    bindings = {
        item.locator: item.evidence_id
        for item in evidence
        if (item.origin_run_id, item.origin_call_id)
        == (root.origin_run_id, root.origin_call_id)
    }
    return (proof.canonical_payload, root.locator.split(".")[1]), bindings, proof


async def resolve_vql_command_source(result_id, relation, context):
    """Bind a proposal to its owned original read, including private control data."""
    (bundle, name), _bindings, proof = await resolve_vql_result(result_id, context)
    item = bundle["items"][name]
    expected = {"domain": relation[0], "view": relation[1]}
    paths = item.get("source_paths", ())
    if item.get("relation") != expected or len(paths) != 1:
        raise ToolInputRepairError(
            f"Read {relation[0]}.{relation[1]} and use that table's result_id"
        )
    source = bundle["sources"][int(paths[0].split(".")[1])]
    return source["data"], proof


def _plan_fields_at(path):
    """Find the owning request model without parsing the rejected program again."""
    owner = Program
    for part in path:
        if isinstance(part, int) and get_origin(owner) is list:
            owner = get_args(owner)[0]
        elif (
            isinstance(owner, type)
            and issubclass(owner, BaseModel)
            and part in owner.model_fields
        ):
            owner = owner.model_fields[part].annotation
        else:
            return ()
    return (
        tuple(owner.model_fields)
        if isinstance(owner, type) and issubclass(owner, BaseModel)
        else ()
    )


def _misplaced_plan_node(arguments):
    """Recognize a single plan node only when its fields identify one owner."""
    if not isinstance(arguments, dict) or not arguments.keys().isdisjoint(
        Program.model_fields
    ):
        return None
    candidates = []
    for group, field in Program.model_fields.items():
        if get_origin(field.annotation) is not list:
            continue
        node = get_args(field.annotation)[0]
        if not isinstance(node, type) or not issubclass(node, BaseModel):
            continue
        if arguments.keys() <= node.model_fields.keys() and all(
            name in arguments
            for name, prop in node.model_fields.items()
            if prop.is_required()
        ):
            candidates.append((group, node))
    if len(candidates) != 1:
        return None
    group, node = candidates[0]
    message = f"A {node.__name__} belongs inside Program.{group}[]."
    if node is Query:
        message += " Pass domain and where for a single filtered relation."
    return {"type": "misplaced_plan_node", "loc": (), "msg": message}


def _validation_error(
    error, *, arguments=None, plan=None, catalog=None, direct=False, prefix=()
):
    errors = error.errors(include_input=False, include_url=False, include_context=False)
    if misplaced := _misplaced_plan_node(arguments):
        errors = [misplaced]
    for item in errors:
        path = item["loc"]
        # Discriminated predicate branches are internal, never authored path segments.
        path = tuple(
            part
            for i, part in enumerate(path)
            if not (
                i >= 2
                and path[i - 2] in ("where", "having", "predicates")
                and isinstance(path[i - 1], int)
                and part in ("predicate", "predicate_group")
            )
        )
        location = (
            path[2:] if direct and path[:2] in (("queries", 0), ("views", 0)) else path
        )
        item["loc"] = (*prefix, *location)
        if plan is None and item["type"] == "extra_forbidden":
            fields = _plan_fields_at(path[:-1])
            if (
                len(path) == 3
                and path[0] == "queries"
                and path[-1] in Selection.model_fields
            ):
                item["msg"] += (
                    f"; pass {path[-1]} on the single relation, or put it "
                    "on the consuming views[] entry in a graph"
                )
            elif fields:
                item["msg"] += f"; accepted fields: {', '.join(fields)}"
        if (
            plan is not None
            and len(path) >= 3
            and path[0] == "queries"
            and path[2] == "parameters"
        ):
            query = plan.queries[path[1]]
            item["operation"] = {"domain": query.domain, "view": query.view}
            if item["type"] == "extra_forbidden" and len(path) == 4:
                relation = catalog.resolve(query.domain, query.view)
                names = ", ".join(relation.parameters.model_fields) or "(none)"
                item["msg"] += f"; accepted parameters: {names}"
    return ToolInputRepairError("Invalid VQL plan", details={"errors": errors})


def relation_program(arguments, catalog, *, deliver=None):
    selection = dict(arguments)
    domain = selection.pop("domain")
    view = selection.pop("view", "default")
    query = {
        "name": "source",
        "domain": domain,
        "view": view,
        "parameters": selection.pop("parameters", {}),
        "all_rows": selection.pop("all_rows", False),
    }
    if "fresh" in selection:
        query["fresh"] = selection.pop("fresh")
    if deliver is not None:
        if selection:
            raise ToolInputRepairError("Select projection fields in deliver only")
        return {"queries": [{**query, "name": "plan"}], "deliver": deliver}
    if (
        isinstance(domain, str)
        and isinstance(view, str)
        and selection.get("columns") is None
        and not any(selection.get(k) for k in ("derive", "group_by", "aggregates"))
    ):
        try:
            relation = catalog.resolve(domain, view)
        except ValueError as exc:
            raise ToolInputRepairError(str(exc)) from exc
        if not selection and tuple(relation.columns) == tuple(relation.default_columns):
            return {"queries": [{**query, "name": "selected"}]}
        selection["columns"] = list(relation.default_columns)
    return {
        "queries": [query],
        "views": [{"name": "selected", "source": "source", **selection}],
    }


def parse_vql_program(arguments, *, direct=False, prefix=()):
    """Parse graph syntax once, at the boundary that selected that form."""
    try:
        return Program.model_validate(arguments)
    except ValidationError as exc:
        raise _validation_error(
            exc, arguments=arguments, direct=direct, prefix=prefix
        ) from exc


async def prepare_vql(arguments, context, *, engine, deliver=None):
    """Bind the graph to the run's selected sources and authenticated proofs."""
    from vestry.orchestrator.runtime_context import get_suggestion_sources

    sources = get_suggestion_sources()
    if sources is not None and "ledger" not in sources:
        raise PermissionError("Ledger is not selected for this suggestion run")
    revised_source = None
    revision = arguments if isinstance(arguments, ScenarioRevision) else None
    if revision is not None:
        from vestry.vql.projection_history import ProjectionHistory, bind_revision

        history = ProjectionHistory(
            context.attribution_run.reference_index().result_roots.values(),
            ledger_id=context.invocation.ledger_id,
        )
        try:
            result_id = history.select(revision)
        except ValueError as exc:
            raise ToolInputRepairError(str(exc)) from exc
        revision = revision.model_copy(update={"result_id": result_id})
        (bundle, name), _, _ = await resolve_vql_result(result_id, context)
        if bundle["items"][name]["result_id"] != revision.result_id:
            raise ToolInputRepairError("The calculation does not own this result")
        try:
            arguments, revised_source, witnesses = bind_revision(
                revision,
                ledger_id=context.invocation.ledger_id,
                run=context.attribution_run,
                catalog=engine.catalog,
                bundle=bundle,
                name=name,
            )
        except ValueError as exc:
            raise ToolInputRepairError(f"Invalid scenario revision: {exc}") from exc
    direct = (
        isinstance(arguments, dict)
        and "domain" in arguments
        and arguments.keys().isdisjoint((*Program.model_fields, "name", "source"))
    )
    if deliver is not None and not direct:
        raise ToolInputRepairError("Put deliver inside program for a query graph")
    plan = (
        arguments
        if isinstance(arguments, Program)
        else parse_vql_program(
            relation_program(arguments, engine.catalog, deliver=deliver)
            if direct
            else arguments,
            direct=direct,
        )
    )
    resolved = {}
    proofs = {}
    bindings = {}
    if plan.inputs:
        from vestry.vql.contracts import FactInput
        from vestry.vql.inputs import bind_inputs

        references = context.attribution_run.reference_index()
        evidence = {}
        for node in plan.inputs:
            if isinstance(node, FactInput):
                item = references.evidence_for_reference(node.ref)
                if item is None:
                    raise ToolInputRepairError(f"Unknown source field {node.ref!r}")
                evidence[node.name] = item
        from vestry.canonical_json import canonical_json_bytes

        async def capture_inputs():
            return bind_inputs(plan.inputs, evidence)

        bundle, _ = await read_source(
            (
                "vql_inputs",
                canonical_json_bytes(
                    [node.model_dump(mode="json") for node in plan.inputs]
                ),
                tuple((name, item.evidence_id) for name, item in evidence.items()),
            ),
            capture_inputs,
        )
        resolved.update((node.name, (bundle, node.name)) for node in plan.inputs)
    for reuse in plan.reuse:
        captured, owned, proof = await resolve_vql_result(reuse.result_id, context)
        resolved[reuse.name] = captured
        bindings[reuse.name] = owned
        if proof is not None:
            proofs[proof.snapshot_id] = proof
    try:
        query = engine.prepare(plan, reused=resolved, evidence_bindings=bindings)
        if revised_source is not None:
            query = replace(query, revised_source=revised_source)
        elif any(read.relation.revise for read in query.plan.reads):
            from vestry.vql.projection_history import ProjectionHistory

            run = context.attribution_run
            history = ProjectionHistory(
                run.reference_index().result_roots.values(),
                ledger_id=context.invocation.ledger_id,
            )
            history.validate_reads(query.plan.reads, run.run_id)
        if exports := query.plan.detail_exports:
            outputs = ", ".join(dict.fromkeys(repr(name) for name, _ in exports))
            sources = ", ".join(
                dict.fromkeys(
                    f"{read.query.name!r} ({read.relation.domain}.{read.relation.view})"
                    for _, read in exports
                )
            )
            raise ValueError(
                f"Unbounded detail in outputs {outputs} from queries {sources}. "
                "Set where on the selected relation to return all matches. "
                "Use aggregates for totals or limit for a preview."
            )
    except ValidationError as exc:
        raise _validation_error(
            exc,
            plan=plan,
            catalog=engine.catalog,
            direct=direct,
            prefix=("program",) if isinstance(arguments, Program) else (),
        ) from exc
    except ValueError as exc:
        raise ToolInputRepairError(f"Invalid VQL plan: {exc}") from exc
    return PreparedToolArguments(
        handler_arguments={"query": query},
        snapshot_arguments=(
            {
                "revise": revision.model_dump(mode="json"),
                **({"deliver": deliver.model_dump(mode="json")} if deliver else {}),
                **({"source_bindings": witnesses} if witnesses else {}),
            }
            if revision is not None
            else plan.model_dump(mode="json", exclude_unset=True)
            if isinstance(arguments, Program)
            else {**arguments, "deliver": deliver.model_dump(mode="json")}
            if deliver is not None
            else arguments
        ),
        input_proof_refs=tuple(s.snapshot_id for s in proofs.values()),
    )


async def execute_vql(program, context, *, engine, deliver=None):
    """Run and publish a read inside the active owner's scoped query session."""
    prepared = await prepare_vql(program, context, engine=engine, deliver=deliver)
    bundle = await engine.execute_prepared(prepared.handler_arguments["query"])
    return await publish_vql_result(prepared.snapshot_arguments, bundle, context)


def write_reference_value(reference, context):
    """Resolve an owned field at the command boundary, without a code-side export."""
    item = context.attribution_run.reference_index().evidence_for_reference(reference)
    if item is None:
        raise ToolInputRepairError(f"Unknown source field {reference!r}")
    if item.quantity is not None:
        return item.quantity.decimal_value
    literal = item.literal
    if literal.datatype == "null":
        return None
    if literal.datatype == "boolean":
        return literal.lexical_value == "true"
    return literal.lexical_value
