"""Test adapter for registered non-domain evidence contracts; no name fallback."""

from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.orchestrator.tools.evidence import (
    TOOL_EVIDENCE_CONFIGS,
    _evidence_spec_for_tool,
)


def materialize_configured_evidence(name, payload):
    assert name in TOOL_EVIDENCE_CONFIGS, name
    return materialize_tool_evidence(
        name, payload, _evidence_spec_for_tool(name)
    ).payload
