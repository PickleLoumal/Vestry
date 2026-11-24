"""Proposal-card transport for native VQL domain commands."""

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
    ToolResultSpec,
    ToolRuntimeSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.vql.catalog import command_schema
from vestry.vql.contracts import CommandInputError, Write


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
            "Manual mode waits for card approval; Approve for me uses the saved "
            "approval preference. Domain and action select the command contract. "
            "A proposal block selects the returned group_id and places the card in the answer."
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
            group="ledger",
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
            result_kind="approval",
        ),
        catalog=ToolCatalogSpec(
            contract_version="6",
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
