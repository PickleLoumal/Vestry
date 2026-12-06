"""Native model tools for the VQL catalog, query algebra, and ledger proposals."""

import json

from pydantic import ValidationError

from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    PreparedToolArguments,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolInputContractError,
    ToolInputRepairError,
    ToolPermissionSpec,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.vql.catalog import command_schema
from vestry.vql.contracts import CommandInputError, Program, Query, Selection, Write


def native_vql_output(published):
    return {**published.preview(20), "proof_refs": list(published.proof_refs)}


def native_vql_reference_preview(output, budget=None):
    """Pack attributable cells first, keeping the full selection available by ID."""

    def size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    items = output["items"]
    visible = {}
    preview = {
        "protocol": output["protocol"],
        "items": visible,
        "output_count": len(items),
        "fetch_scope": "Rows are a preview. Fetch omitted fields and evidence by path. "
        "Use program.reuse with result_id for the complete selected relation.",
    }
    if "committed" in output:
        preview["committed"] = output["committed"]
    remaining = min(8000, budget if budget is not None else 8000) - size(preview)
    if remaining < 0:
        count_only = {"output_count": len(items)}
        return count_only if budget is None or size(count_only) <= budget else {}

    def insert(target, key, value):
        nonlocal remaining
        cost = size({key: value}) - 2 + bool(target)
        if cost <= remaining:
            target[key] = value
            remaining -= cost

    for name, item in items.items():
        handle = {
            key: item[key]
            for key in (
                "result_id",
                "answer_token",
                "row_count",
                "availability",
                "coverage",
            )
        }
        insert(visible, name, {**handle, "rows": [], "rows_previewed": 0})

    def append_row(name, row):
        nonlocal remaining
        target = visible[name]
        count = len(target["rows"])
        cost = size(row) + bool(count) + len(str(count + 1)) - len(str(count))
        if cost <= remaining:
            target["rows"].append(row)
            target["rows_previewed"] = count + 1
            remaining -= cost

    # A large table or a metric's lineage should not crowd out sibling values.
    for name in visible:
        item = items[name]
        if len(item["rows"]) == 1:
            append_row(name, item["rows"][0])

    for name, target in visible.items():
        item = items[name]
        if "committed" in output and item.get("meaning"):
            insert(target, "meaning", item["meaning"])
        if item["scope"].get("scope_kind") != "named_metric":
            for key in ("relation", "grain"):
                insert(target, key, item[key])
            insert(target, "fields", list(item["columns"]))
            insert(target, "scope", item["scope"])

    # Share space across tables, always returning a contiguous prefix from each.
    for index in range(max((len(items[name]["rows"]) for name in visible), default=0)):
        for name, target in visible.items():
            rows = items[name]["rows"]
            if len(rows) > 1 and len(target["rows"]) == index < len(rows):
                append_row(name, rows[index])

    return preview


def native_vql_result_spec():
    from vestry.orchestrator.tool_result_store import DEFAULT_MODEL_TOOL_RESULT_CHARS
    from vestry.orchestrator.vql_runtime import restore_vql_proofs
    from vestry.vql.activity import project_result_activity

    async def restore(output, context):
        await restore_vql_proofs(output["proof_refs"], context)

    return ToolResultSpec(
        persist_above_chars=DEFAULT_MODEL_TOOL_RESULT_CHARS,
        model_projector=lambda output: {
            key: value for key, value in output.items() if key != "proof_refs"
        },
        preview_projector=native_vql_reference_preview,
        event_projector=project_result_activity,
        snapshot_policy=ToolResultSnapshotPolicy.NONE,
        restore_output=restore,
    )


def make_vql_read_tools(engine, commands):
    from vestry.application.services.ledger_commands.approval_catalog import (
        PROPOSAL_COMMANDS,
    )
    from vestry.orchestrator.vql_runtime import execute_vql
    from vestry.vql.catalog import describe_catalog, parameter_schema
    from vestry.vql.sdk.ledger_client import read_program

    selection = parameter_schema(Selection)
    sources = parameter_schema(Query)["properties"]
    schema = {
        "type": "object",
        "additionalProperties": False,
        "$defs": selection["$defs"],
        "properties": {
            **{
                key: sources[key]
                for key in ("domain", "view", "parameters", "all_rows")
            },
            **selection["properties"],
            "program": {
                "type": "object",
                "additionalProperties": True,
                "description": "Pass program alone. queries bind named sources (name, domain, view, parameters, all_rows). Put where, group_by and aggregates in views over a named source. Use vql_describe(program=true) for the full schema.",
            },
        },
    }

    def prepare(arguments, context):
        if "program" in arguments:
            if len(arguments) != 1:
                raise ToolInputRepairError("Pass program alone for a query graph")
            program = arguments["program"]
        else:
            if "domain" not in arguments:
                raise ToolInputRepairError(
                    "Pass a relation domain, or a program for a query graph"
                )
            source = dict(arguments)
            program = read_program(
                source.pop("domain"),
                source.pop("view", "default"),
                source.pop("parameters", {}),
                source.pop("all_rows", False),
                source,
            )
        return PreparedToolArguments(
            handler_arguments={"program": program, "context": context},
            snapshot_arguments=arguments,
        )

    async def query(arguments):
        published = await execute_vql(
            arguments["program"], arguments["context"], engine=engine
        )
        return native_vql_output(published)

    def prepare_describe(arguments, context):
        return PreparedToolArguments(
            handler_arguments={
                "selectors": arguments,
                "unlimited": context.invocation.unlimited,
            },
            snapshot_arguments=arguments,
        )

    async def describe(arguments):
        selectors = arguments["selectors"]
        if selectors.get("program"):
            if len(selectors) != 1:
                raise ToolInputRepairError("Pass program alone for the graph schema")
            return parameter_schema(Program)
        available = (
            commands.commands.values() if arguments["unlimited"] else PROPOSAL_COMMANDS
        )
        try:
            description = describe_catalog(engine.catalog, available, **selectors)
        except ValueError as exc:
            raise ToolInputRepairError(str(exc)) from exc
        # The catalog describes VQL independently of its host. The chat tool
        # supplies the transport for each kind of operation in this mode.
        description["tools"] = {}
        if description["relations"]:
            description["tools"]["relations"] = "vql_query"
        if description["commands"]:
            description["tools"]["commands"] = (
                "vql_write" if arguments["unlimited"] else "vql_propose"
            )
        return description

    return (
        ToolDef(
            name="vql_query",
            handler=query,
            input_schema=schema,
            description_builder=(
                "Query the ledger directly. Set domain and optional view; put date and field filters "
                "in where, then group_by and aggregates for totals. Each output table includes "
                "a result_id for reuse and answer_token links for reporting. rows_previewed marks a partial display; row_count covers the complete selected table. Use program for "
                "joins, windows, metrics or multiple outputs. Reuse an existing result with "
                "program.reuse when its snapshot, filters, columns, grain and limits cover the "
                "next selection. Query the source for broader coverage or newer data. "
                "vql_describe provides the contract."
            ),
            runtime=ToolRuntimeSpec(prepare_arguments=prepare),
            semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
            display=ToolDisplaySpec(
                user_facing_name="Query ledger",
                group="ledger",
                model_activity_title=True,
                capability_kind="read",
                collapse_kind="read",
                result_kind="table",
            ),
            catalog=ToolCatalogSpec(
                namespace="ledger",
                permission_class="read",
                resource_claims=(ResourceClaim("ledger"),),
                open_input_schema_paths=(
                    "$.properties.parameters",
                    "$.properties.program",
                ),
            ),
            results=native_vql_result_spec(),
        ),
        ToolDef(
            name="vql_describe",
            handler=describe,
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "domain": sources["domain"],
                    "view": {"type": "string"},
                    "action": {"type": "string"},
                    "program": {"const": True, "type": "boolean"},
                },
            },
            description_builder="Discover VQL relations and commands. Supply domain for views and default columns, domain and view for all fields and parameters, domain and action for command parameters, or program=true for the graph grammar.",
            runtime=ToolRuntimeSpec(prepare_arguments=prepare_describe),
            display=ToolDisplaySpec(
                user_facing_name="Read ledger schema",
                group="ledger",
                capability_kind="read",
                collapse_kind="read",
                result_kind="document",
            ),
            catalog=ToolCatalogSpec(namespace="ledger", permission_class="read"),
        ),
    )


def make_vql_write_tool(commands):
    from vestry.orchestrator.vql_runtime import (
        publish_vql_result,
        write_reference_value,
    )
    from vestry.vql.catalog import parameter_schema
    from vestry.vql.contracts import MutationProgram

    schema = parameter_schema(MutationProgram)
    schema["$defs"]["Write"] = command_schema(commands.commands.values())

    async def prepare(arguments, context):
        if not context.invocation.unlimited:
            raise ToolInputRepairError("Direct ledger writes require Unlimited mode")
        try:
            request = MutationProgram.model_validate(arguments)
        except ValidationError as exc:
            raise ToolInputContractError("vql_write", cause=exc) from exc
        return PreparedToolArguments(
            handler_arguments={
                "request": request,
                "command": arguments,
                "context": context,
            },
            snapshot_arguments=arguments,
        )

    async def write(arguments):
        context = arguments["context"]
        bundle = await commands.execute_program(
            arguments["request"],
            resolve_reference=lambda ref: write_reference_value(ref, context),
        )
        published = await publish_vql_result(arguments["command"], bundle, context)
        return native_vql_output(published)

    return ToolDef(
        name="vql_write",
        handler=write,
        input_schema=schema,
        description_builder=(
            "Commit ledger changes in Unlimited mode. Pass a nonempty commands array, "
            "with one element per named command in the same transaction. Use vql_describe for "
            "the selected command. Read the returned rows for the actual effect."
        ),
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
            prepare_arguments=prepare,
            input_validation="preparation",
        ),
        semantics=ToolSemanticsSpec(is_enabled=lambda request: request.unlimited),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _: PermissionDecision.allow()
        ),
        display=ToolDisplaySpec(
            user_facing_name="Update ledger",
            model_activity_title=True,
            group="ledger",
            capability_kind="action",
            result_kind="table",
        ),
        catalog=ToolCatalogSpec(
            namespace="ledger",
            permission_class="write",
            open_input_schema_paths=(
                "$.$defs.Write.properties.parameters",
                "$.$defs.Write.properties.bindings",
            ),
            resource_claims=(ResourceClaim("ledger", access="write"),),
        ),
        results=native_vql_result_spec(),
    )


def make_vql_proposal_tool(market_data_provider, proposal_service, workspace=None):
    from vestry.application.services.ledger_commands.approval_catalog import (
        PROPOSAL_COMMANDS,
    )
    from vestry.application.services.ledger_commands.context import (
        current_command_request,
    )
    from vestry.application.services.ledger_commands.service import (
        LedgerCommandService,
        submit_proposal,
    )
    from vestry.application.services.ledger_evidence import (
        extract_credit_card_proposal_evidence,
    )
    from vestry.application.services.proposal_models import (
        grouped_proposal_tool_output_schema,
        validate_grouped_proposal_tool_result,
    )

    service = LedgerCommandService(market_data_provider, workspace)

    async def prepare(arguments, context):
        from vestry.application.services.ledger_commands.contracts import (
            SourceBoundCommand,
        )
        from vestry.orchestrator.vql_runtime import (
            resolve_vql_command_source,
            write_reference_value,
        )

        try:
            request = Write.model_validate(arguments)
        except ValidationError as exc:
            raise ToolInputContractError("vql_propose", cause=exc) from exc
        try:
            command, parameters = service.bind(
                request,
                resolve_reference=lambda ref: write_reference_value(ref, context),
            )
        except ValidationError as exc:
            raise ToolInputContractError(
                "vql_propose", cause=exc, path_prefix=("parameters",)
            ) from exc
        except CommandInputError as exc:
            raise ToolInputRepairError(str(exc)) from exc
        source, proof = None, None
        if isinstance(parameters, SourceBoundCommand):
            source, proof = await resolve_vql_command_source(
                parameters.source_result_id, parameters.source_relation, context
            )
        return PreparedToolArguments(
            handler_arguments={
                "command": command,
                "parameters": parameters,
                "source": source,
                "approval_grant_id": context.invocation.auto_approval_grant,
            },
            snapshot_arguments=arguments,
            input_proof_refs=(proof.snapshot_id,) if proof is not None else (),
        )

    async def propose(arguments):
        context = current_command_request()
        prepared = await service.prepare_validated(
            arguments["command"],
            arguments["parameters"],
            context=context,
            source=arguments["source"],
        )
        return await submit_proposal(
            prepared,
            proposal_service=proposal_service,
            context=context,
            approval_grant_id=arguments["approval_grant_id"],
        )

    return ToolDef(
        name="vql_propose",
        handler=propose,
        input_schema=command_schema(PROPOSAL_COMMANDS),
        description_builder=(
            "Prepare a VQL domain command in the existing proposal card. "
            "The card displays the proposed changes. Use the saved "
            "approval preference and check proposal_state for the outcome."
        ),
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
            prepare_arguments=prepare,
            input_validation="preparation",
        ),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _context: PermissionDecision.allow()
        ),
        display=ToolDisplaySpec(
            user_facing_name="Prepare financial changes",
            model_activity_title=True,
            group="ledger",
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
            result_kind="approval",
        ),
        catalog=ToolCatalogSpec(
            contract_version="7",
            open_input_schema_paths=("$.properties.parameters",),
            namespace="ledger",
            permission_class="write",
            resource_claims=(ResourceClaim("ledger", access="write"),),
        ),
        evidence=ToolEvidenceSpec(
            extractors=(extract_credit_card_proposal_evidence,), requires_evidence=False
        ),
        results=ToolResultSpec(
            output_schema=grouped_proposal_tool_output_schema(),
            validate_output=validate_grouped_proposal_tool_result,
            never_persist=True,
            model_view="interaction_ref",
        ),
    )
