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
from vestry.vql.contracts import (
    CommandInputError,
    Delivery,
    Program,
    ScenarioRevision,
    Selection,
    Write,
)


def native_vql_output(published):
    preview = published.preview(20)
    fields = published.publication_fields(preview["items"])
    return {
        **preview,
        **({"published_fields": list(fields)} if fields else {}),
        "proof_refs": list(published.proof_refs),
    }


def native_vql_model_output(output):
    """Expose the layout action separately from the cell evidence in a VQL receipt."""
    projected = {
        key: value
        for key, value in output.items()
        if key not in {"proof_refs", "published_fields"}
    }
    if "items" in projected:
        tables = {}
        for name, item in projected["items"].items():
            table = item.copy()
            table["table_token"] = table.pop("answer_token")
            tables[name] = table
        projected["items"] = tables
    return projected


def native_vql_preview(output, budget=None):
    """Pack attributable cells first, keeping the full selection available by ID."""

    if not isinstance(output, dict) or "items" not in output:
        return output

    def size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    items = output["items"]
    visible = {}
    preview = {"protocol": output["protocol"], "items": visible}
    if "committed" in output:
        preview["committed"] = output["committed"]
    remaining = min(8000, budget if budget is not None else 8000) - size(preview)

    def insert(target, key, value):
        nonlocal remaining
        cost = size({key: value}) - 2 + bool(target)
        if cost <= remaining:
            target[key] = value
            remaining -= cost

    for name, item in items.items():
        # Each output must remain addressable even when the preview budget is exhausted.
        handle = {
            "result_id": item["result_id"],
            "table_token": item["table_token"],
            "rows": [],
            "rows_previewed": 0,
        }
        remaining -= size({name: handle}) - 2 + bool(visible)
        visible[name] = handle

    for name, target in visible.items():
        for key in ("row_count", "availability", "coverage"):
            insert(target, key, items[name][key])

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
        if item["scope"].get("scope_kind") == "named_metric":
            if "fact_token" in item:
                insert(target, "fact_token", item["fact_token"])
            insert(target, "fields", item["columns"])
            insert(target, "scope", item["scope"])
        else:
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
    from vestry.orchestrator.vql_runtime import restore_vql_proofs
    from vestry.vql.activity import project_result_activity

    async def restore(output, context):
        await restore_vql_proofs(output["proof_refs"], context)

    return ToolResultSpec(
        never_persist=True,
        fetch_tool_name=None,
        model_projector=native_vql_model_output,
        preview_projector=native_vql_preview,
        event_projector=project_result_activity,
        snapshot_policy=ToolResultSnapshotPolicy.NONE,
        restore_output=restore,
    )


def make_vql_read_tools(engine, commands):
    from vestry.application.services.ledger_commands.approval_catalog import (
        PROPOSAL_COMMANDS,
    )
    from vestry.orchestrator.vql_runtime import execute_vql, parse_vql_program
    from vestry.vql.catalog import describe_catalog, parameter_schema

    selection = parameter_schema(Selection)
    common_fields = []
    for relation in engine.catalog:
        if relation.view == "default":
            fields = dict.fromkeys((*relation.keys, *relation.default_columns))
            common_fields.append(f"{relation.domain}({', '.join(fields)})")
    if common_fields:
        selection["properties"]["columns"]["description"] += (
            " Key and default fields by domain on the default view: "
            + ", ".join(common_fields)
            + "."
        )
    program = parameter_schema(Program)
    revision = parameter_schema(ScenarioRevision)
    definitions = program.pop("$defs")
    definitions.update(revision.pop("$defs"))
    sources = definitions["Query"]["properties"]
    schema = {
        "type": "object",
        "additionalProperties": False,
        "$defs": definitions,
        "oneOf": [
            {
                "required": ["domain"],
                "not": {"anyOf": [{"required": ["program"]}, {"required": ["revise"]}]},
            },
            {
                "required": ["revise"],
                "propertyNames": {
                    "enum": ["revise", "deliver", "final_answer", "activity_title"]
                },
            },
            {
                "required": ["program"],
                "propertyNames": {
                    "enum": ["program", "final_answer", "activity_title"]
                },
            },
        ],
        "properties": {
            **{
                key: sources[key]
                for key in ("domain", "view", "parameters", "all_rows", "fresh")
            },
            **selection["properties"],
            "program": program,
            "revise": revision,
            "deliver": {"$ref": "#/$defs/Delivery"},
            "final_answer": {
                "type": "boolean",
                "description": (
                    "End chat with the selected values only. Omit if the request "
                    "also needs an explanation, table, approval or further action."
                ),
            },
        },
    }

    def prepare(arguments, context):
        snapshot = arguments
        arguments = dict(arguments)
        arguments.pop("final_answer", None)
        deliver = None
        if "deliver" in arguments:
            try:
                deliver = Delivery.model_validate(arguments.pop("deliver"))
            except ValidationError as exc:
                raise ToolInputRepairError(f"Invalid field delivery: {exc}") from exc
        if "revise" in arguments:
            if len(arguments) != 1:
                raise ToolInputRepairError("Pass revise alone for an assumption change")
            try:
                program = ScenarioRevision.model_validate(arguments["revise"])
            except ValidationError as exc:
                raise ToolInputRepairError(f"Invalid scenario revision: {exc}") from exc
        elif "program" in arguments:
            if len(arguments) != 1 or deliver is not None:
                raise ToolInputRepairError("Pass program alone for a query graph")
            program = parse_vql_program(arguments["program"], prefix=("program",))
        else:
            if "domain" not in arguments:
                raise ToolInputRepairError(
                    "Pass a relation domain, or a program for a query graph"
                )
            program = arguments
        return PreparedToolArguments(
            handler_arguments={
                "program": program,
                "context": context,
                "deliver": deliver,
            },
            snapshot_arguments=snapshot,
        )

    async def query(arguments):
        published = await execute_vql(
            arguments["program"],
            arguments["context"],
            engine=engine,
            deliver=arguments["deliver"],
        )
        return native_vql_output(published)

    def prepare_describe(arguments, context):
        return PreparedToolArguments(
            handler_arguments={
                "selectors": arguments,
                "context": context,
            },
            snapshot_arguments=arguments,
        )

    async def describe(arguments):
        selectors = arguments["selectors"]
        if selectors.get("program"):
            if len(selectors) != 1:
                raise ToolInputRepairError("Pass program alone for the graph schema")
            return parameter_schema(Program)
        context = arguments["context"]
        unlimited = context.invocation.unlimited
        available = commands.commands.values() if unlimited else PROPOSAL_COMMANDS
        try:
            description = describe_catalog(engine.catalog, available, **selectors)
        except ValueError as exc:
            raise ToolInputRepairError(str(exc)) from exc
        # The catalog describes VQL independently of its host. The chat tool
        # supplies the transport for each kind of operation in this mode.
        transports = {
            "relations": "vql_query",
            "commands": "vql_write" if unlimited else "vql_propose",
        }
        description["tools"] = {
            kind: name
            for kind, name in transports.items()
            if description[kind] and context.declares(name)
        }
        return description

    return (
        ToolDef(
            name="vql_query",
            handler=query,
            input_schema=schema,
            description_builder=(
                "Query a ledger domain and optional view. Use top-level where, e.g. "
                '[{"field":"description","op":"contains","value":"coffee"}] for '
                "transaction.default. Use parameters only for inputs declared by "
                "vql_describe. Select columns, group_by and aggregates directly. "
                "For joins, windows or metrics, bind sources in program.queries "
                "and filter them in program.views. row_count covers the selection, "
                "rows_previewed the displayed subset. financial.expense_categories "
                "returns amount, percentage and count."
            ),
            prompt_builder=(
                "Calculate cash and surplus scenarios with vql_query using "
                "domain=financial, view=projection. Use revise for changes. "
                "Select projection fields with deliver or program.deliver, "
                "computed metrics with program.publish. For figures alone "
                "select the requested values in one call with final_answer=true."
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
                contract_version="2",
                permission_class="read",
                resource_claims=(ResourceClaim("ledger"),),
                open_input_schema_paths=(
                    "$.properties.parameters",
                    "$.$defs.Query.properties.parameters",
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
                model_activity_title=True,
                capability_kind="read",
                collapse_kind="read",
                result_kind="document",
            ),
            catalog=ToolCatalogSpec(
                namespace="ledger", permission_class="read", contract_version="2"
            ),
            results=ToolResultSpec(never_persist=True, fetch_tool_name=None),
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
            "Commit named ledger commands in one transaction. Use vql_describe "
            "for the selected command's parameters."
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
            "Prepare a ledger change under the saved approval preference. "
            "Returns proposal_state and any required approval card."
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
            fetch_tool_name=None,
        ),
    )
