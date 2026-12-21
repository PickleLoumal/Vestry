"""A process restart restores native facts from the completed coding receipt."""

from dataclasses import replace

import pytest

from tests.orchestrator.test_analysis_workspace_tools import _failed_result
from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.analysis_workspace import (
    _tool_output,
    make_analysis_tool_defs,
)
from vestry.runtime.durable_intent import DurableToolExecutionDecision


@pytest.mark.asyncio
async def test_last_receipt_restores_complete_dependency_graph_into_empty_run():
    from vestry.orchestrator.vql_runtime import restore_vql_results
    from vestry.query_session import QuerySession, query_session_scope

    service, calls = engine(n=4)
    runtime = NativeRuntime(service)
    with query_session_scope(QuerySession(), "ledger"):
        first = await runtime.query(
            {"queries": [{"name": "first", "domain": "transaction"}]}
        )
        last = await runtime.query(
            {
                "reuse": [
                    {
                        "name": "prior",
                        "result_id": inspect_publication(first)["items"]["first"][
                            "result_id"
                        ],
                    }
                ],
                "views": [
                    {
                        "name": "total",
                        "source": "prior",
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
            }
        )
    tasks = {}
    restored = NativeRuntime(proof_tasks=tasks)
    restored.proofs.extend(runtime.proofs)
    count = len(restored.proofs)
    await restore_vql_results({"ledger_results": [last.receipt]}, restored.context)
    assert len(calls) == 1
    assert len(restored.proofs) == count
    assert restored.run.freeze().evidence == runtime.run.freeze().evidence
    assert restored.run.freeze().formulas == runtime.run.freeze().formulas
    assert len(tasks) == count
    assert all(task.result().attempts == 0 for task in tasks.values())
    answer = AnswerAttributor.compile_results(
        references=(inspect_publication(last)["items"]["total"]["ref"],),
        evidence=restored.run.freeze(),
    )
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id="native-test",
            source_snapshots=tuple(restored.proofs),
        ).status
        == "passed"
    )


@pytest.mark.asyncio
async def test_durable_code_replay_restores_native_proofs_without_query_or_write():
    service, calls = engine(n=4)
    runtime = NativeRuntime(service)

    class Store:
        saved = None

        async def admit_tool_execution_attempt(self, **_kwargs):
            return True

        async def record_tool_execution_stage(self, **_kwargs):
            return True

        async def begin_tool_execution(self, **_kwargs):
            return DurableToolExecutionDecision(
                action="replay" if self.saved else "execute",
                journal_call_id="outer",
                output=self.saved,
            )

        async def complete_tool_execution(self, **kwargs):
            self.saved = kwargs["output"]
            return True

    store = Store()
    publications = []

    async def execute(_):
        publication = await runtime.query(
            {"queries": [{"name": "rows", "domain": "transaction"}]}
        )
        publications.append(publication)
        from vestry.query_session import QuerySession, query_session_scope

        with query_session_scope(QuerySession(), "ledger"):
            from dataclasses import replace

            runtime.context = replace(
                runtime.context,
                evidence_resolver=EvidenceAuthoringResolver.from_snapshot(
                    runtime.run.freeze()
                ),
            )
            aggregate = await runtime.query(
                {
                    "reuse": [
                        {
                            "name": "previous",
                            "result_id": inspect_publication(publication)["items"][
                                "rows"
                            ]["result_id"],
                        }
                    ],
                    "views": [
                        {
                            "name": "total",
                            "source": "previous",
                            "aggregates": [
                                {"name": "amount", "op": "sum", "field": "amount"}
                            ],
                        }
                    ],
                }
            )
        publications.append(aggregate)
        return _tool_output(
            _failed_result("command_execution_failed").model_copy(
                update={"ledger_results": tuple(p.receipt for p in publications)}
            ),
            chat_session_id=runtime.run.session_id,
        )

    tool = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[0]
    tool = replace(
        tool, handler=execute, runtime=replace(tool.runtime, prepare_arguments=None)
    )

    def handlers(run):
        return build_runtime_tool_handlers(
            custom_tool_handlers={tool.name: execute},
            tool_defs=(tool,),
            attribution_run=run,
            intent_store=store,
            intent_user_id="user",
            intent_session_id=run.session_id,
            intent_run_id=run.run_id,
            intent_lease_id="lease",
            snapshot_user_id="user",
            source_snapshot_sink=runtime.persist,
            source_snapshot_resolver=runtime.resolve,
            request_ctx=ToolPoolRequest(unlimited=True),
        )

    await handlers(runtime.run)["analysis_exec"]({"cmd": "false"}, call_id="first")
    original = runtime.run.freeze()
    restored = AttributionRun.open(
        run_id=original.run_id, session_id=original.session_id
    )
    proofs_before = len(runtime.proofs)
    await handlers(restored)["analysis_exec"]({"cmd": "false"}, call_id="retry")
    assert len(calls) == 1
    assert len(runtime.proofs) == proofs_before
    assert restored.freeze().evidence == original.evidence
    assert restored.freeze().formulas == original.formulas
    table = inspect_publication(publications[0])["items"]["rows"]
    resolver = EvidenceAuthoringResolver.from_snapshot(restored.freeze())
    assert all(
        resolver.evidence_for_reference(cell["ref"])
        for row in table["rows"]
        for cell in row.values()
    )
    answer = AnswerAttributor.compile_results(
        references=(table["ref"],), evidence=restored.freeze()
    )
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id=original.run_id,
            source_snapshots=tuple(runtime.proofs),
        ).status
        == "passed"
    )
