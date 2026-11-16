"""Application-owned proposal submission boundary."""

from vestry.application.services.proposal_models import grouped_tool_result
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.config import settings
from vestry.ledger.repositories.proposal_store import PostgresProposalStore
from vestry.vql.contracts import Write

from .approval_catalog import resolve_proposal_command
from .context import CommandRequestContext, current_command_request
from .handlers import build_command_handlers
from .preparation import LedgerCommandPreparer


def build_proposal_service(*, market_data_provider):
    handlers = build_command_handlers(market_data_provider=market_data_provider)
    return ProposalService(
        store=InMemoryProposalStore()
        if settings.proposal_store_backend == "memory"
        else PostgresProposalStore(),
        executors=handlers.executors,
        revision_builders=handlers.revision_builders,
        payload_normalizers=handlers.payload_normalizers,
        payload_patch_normalizers=handlers.payload_patch_normalizers,
        editable_fields=handlers.editable_fields,
    )


async def submit_proposal(prepared, *, proposal_service, context, approval_grant_id):
    document = await proposal_service.create_group(
        session_id=context.session_id,
        actor=context.actor,
        kind=prepared.kind,
        title=prepared.title,
        summary=prepared.summary,
        entries=prepared.entries,
        approval_grant_id=approval_grant_id,
    )
    return grouped_tool_result(document=document, summary=prepared.title)


class LedgerCommandService:
    def __init__(self, provider, workspace=None):
        self.provider = provider
        self.workspace = workspace

    def parse(self, arguments, *, resolve_reference=None):
        return self.bind(
            Write.model_validate(arguments), resolve_reference=resolve_reference
        )

    def bind(self, request: Write, *, resolve_reference=None):
        command = resolve_proposal_command(request.domain, request.action)
        parameters = request.decode_parameters(command.parameters, resolve_reference)
        return command, parameters

    async def prepare(self, request, *, context=None):
        command, parameters = self.parse(request)
        return await self.prepare_validated(command, parameters, context=context)

    async def prepare_validated(
        self, command, parameters, *, context=None, source=None
    ):
        context = context or current_command_request()
        preparer = LedgerCommandPreparer(
            self.provider, self.workspace, context, source=source
        )
        return await getattr(preparer, command.prepare_method)(
            parameters,
        )

    async def propose(
        self, arguments, *, proposal_service, session_id=None, actor=None
    ):
        context = (
            CommandRequestContext(session_id, actor)
            if session_id is not None and actor is not None
            else current_command_request()
        )
        preferences = await proposal_service.get_approval_preferences(
            actor=context.actor
        )
        prepared = await self.prepare(arguments, context=context)
        return await submit_proposal(
            prepared,
            proposal_service=proposal_service,
            context=context,
            approval_grant_id=preferences.grant_id
            if preferences.mode == "approve_for_me"
            else None,
        )
