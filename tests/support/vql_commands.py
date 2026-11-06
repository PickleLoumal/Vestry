"""Domain command fixtures use the native catalog and application service."""

from dataclasses import replace
from functools import partial

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime
from vestry.application.services.ledger_commands import (
    handlers,
    preparation,
    service,
    support,
)
from vestry.application.services.ledger_commands.approval_catalog import (
    PROPOSAL_COMMANDS,
)
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.vql import build_catalog
from vestry.orchestrator.tools.vql import make_vql_proposal_tool
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


def command_harness(
    proposal_service, *, market_data_provider, analysis_workspace_service=None
):
    tool = make_vql_proposal_tool(
        market_data_provider, proposal_service, analysis_workspace_service
    )

    async def propose(definition, parameters, **context):
        preferences = await proposal_service.get_approval_preferences(
            actor=context["actor"]
        )
        return await invoke_proposal(
            tool,
            {
                "domain": definition.domain,
                "action": definition.action,
                "parameters": parameters,
            },
            auto_approval_grant=preferences.grant_id
            if preferences.mode == "approve_for_me"
            else None,
            **context,
        )

    return (
        [
            {
                "name": f"{d.domain}.{d.action}",
                "parameters": d.parameters.model_json_schema(),
                "description": d.meaning,
            }
            for d in PROPOSAL_COMMANDS
        ],
        {f"{d.domain}.{d.action}": partial(propose, d) for d in PROPOSAL_COMMANDS},
    )


async def invoke_proposal(
    tool, arguments, *, session_id, actor, source=None, auto_approval_grant=None
):
    runtime = NativeRuntime(session_id=session_id)
    runtime.context = replace(
        runtime.context,
        invocation=replace(
            runtime.context.invocation,
            actor_id=actor,
            user_id=actor,
            unlimited=False,
            auto_approval_grant=auto_approval_grant,
        ),
    )
    if source is not None:
        from vestry.application.services.ledger_commands.approval_catalog import (
            resolve_proposal_command,
        )

        definition = resolve_proposal_command(arguments["domain"], arguments["action"])
        domain, view = definition.parameters.source_relation
        read = build_catalog(None).resolve(domain, view)

        async def read_fixture(_parameters):
            return source

        runtime.engine = DomainQueryEngine(
            Catalog([replace(read, execute=read_fixture, extractors=())]),
            session_scope=relational_session,
        )
        parameters = {
            k: v
            for k, v in source["query_scope"].items()
            if k in read.parameters.model_fields
        }
        publication = await runtime.query(
            {
                "queries": [
                    {
                        "name": "source",
                        "domain": domain,
                        "view": view,
                        "parameters": parameters,
                    }
                ]
            }
        )
        arguments = {
            **arguments,
            "parameters": {
                **arguments["parameters"],
                "source_result_id": publication.result["items"]["source"]["result_id"],
            },
        }
    with command_request_scope(session_id=session_id, actor=actor):
        prepared = await tool.runtime.prepare_arguments(arguments, runtime.context)
        return await tool.handler(prepared.handler_arguments)


def patch_command_dependency(monkeypatch, name, value):
    """Substitute a dependency at every command owner exercised by a fixture."""
    owners = [
        module
        for module in (handlers, preparation, service, support)
        if hasattr(module, name)
    ]
    assert owners, name
    for owner in owners:
        monkeypatch.setattr(owner, name, value)
