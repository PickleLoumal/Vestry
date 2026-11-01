"""Result-contract fixture for exercising native bundles without a subprocess."""

from tests.support.vql_projection import evidence_projection, runtime_result
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSpec,
)
from vestry.vql.activity import project_result_activity
from vestry.vql.contracts import Program, validate_bundle
from vestry.vql.results import result_observations


def result_contract(engine=None):
    async def execute(arguments):
        return await engine.execute(arguments)

    return ToolDef(
        name="native_query_fixture",
        handler=execute,
        input_schema=Program.model_json_schema(),
        display=ToolDisplaySpec(capability_kind="analysis"),
        evidence=ToolEvidenceSpec(extractors=(result_observations,)),
        results=ToolResultSpec(
            validate_output=validate_bundle,
            model_projector=evidence_projection,
            event_projector=lambda payload: project_result_activity(
                runtime_result(payload)
            ),
        ),
    )
