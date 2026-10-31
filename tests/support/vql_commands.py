"""Domain command fixtures use the native catalog and application service."""

from functools import partial

from vestry.application.services.ledger_commands import (
    handlers,
    preparation,
    service,
    support,
)
from vestry.application.services.ledger_commands.approval_catalog import (
    PROPOSAL_COMMANDS,
)
from vestry.application.services.ledger_commands.service import (
    LedgerCommandService,
)


def command_harness(
    proposal_service, *, market_data_provider, analysis_workspace_service=None
):
    commands = LedgerCommandService(market_data_provider, analysis_workspace_service)

    async def propose(definition, parameters, **context):
        return await commands.propose(
            {
                "domain": definition.domain,
                "action": definition.action,
                "parameters": parameters,
            },
            proposal_service=proposal_service,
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
