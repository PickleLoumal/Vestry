"""Native execution fixtures using the production publisher and proof snapshots."""

from functools import partial

from tests.support.vql_projection import inspect_publication
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
from vestry.orchestrator.tool_contract import ToolRuntimePreparationContext
from vestry.orchestrator.tool_runtime_context import ToolInvocationContext
from vestry.orchestrator.tool_runtime_handlers import publish_tool_result
from vestry.orchestrator.vql_runtime import (
    prepare_vql,
    publish_vql_result,
)


class NativeRuntime:
    def __init__(
        self,
        engine=None,
        *,
        run_id="native-test",
        session_id="native-session",
        run=None,
        proof_tasks=None,
    ):
        self.engine = engine
        self.run = run or AttributionRun.open(run_id=run_id, session_id=session_id)
        run_id, session_id = self.run.run_id, self.run.session_id
        self.proofs = []
        self.bundles = []
        self.publications = []
        self.context = ToolRuntimePreparationContext(
            declares=frozenset().__contains__,
            attribution_run=self.run,
            evidence_resolver=EvidenceAuthoringResolver.from_snapshot(
                self.run.freeze()
            ),
            invocation=ToolInvocationContext(
                actor_id="user",
                user_id="user",
                session_id=session_id,
                run_id=run_id,
                canonical_call_id="native-call",
                provider_call_id="provider-call",
                provider_turn=0,
                tool_ref="analysis_exec@1",
                tool_snapshot_id=None,
                ledger_id=None,
                unlimited=True,
            ),
            source_snapshot_resolver=self.resolve,
            publish_result=partial(
                publish_tool_result,
                attribution_run=self.run,
                snapshot_user_id="user",
                snapshot_ledger_id=None,
                source_snapshot_sink=self.persist,
                source_snapshot_tasks=proof_tasks,
            ),
        )

    async def persist(self, snapshot):
        self.proofs.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    async def resolve(self, references):
        wanted = {(ref.run_id, ref.call_id) for ref in references}
        return tuple(p for p in self.proofs if (p.run_id, p.call_id) in wanted)

    async def publish(self, bundle, arguments=None):
        self.bundles.append(bundle)
        publication = await publish_vql_result(arguments or {}, bundle, self.context)
        self.publications.append(publication)
        return publication

    async def query(self, program):
        prepared = await prepare_vql(program, self.context, engine=self.engine)
        bundle = await self.engine.execute_prepared(prepared.handler_arguments["query"])
        return await self.publish(bundle, program)

    async def write(self, arguments, executor):
        from vestry.orchestrator.tools.vql import make_vql_write_tool

        tool = make_vql_write_tool(executor)
        prepared = await tool.runtime.prepare_arguments(arguments, self.context)
        return await tool.handler(prepared.handler_arguments)

    async def result(self, result_id):
        return next(
            item
            for publication in self.publications
            for item in inspect_publication(publication)["items"].values()
            if item["result_id"] == result_id
        )


def returned_item(publication, name):
    return publication.result["items"][name]
