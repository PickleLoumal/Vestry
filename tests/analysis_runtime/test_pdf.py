"""The PDF plugin uses standard Python/Poppler commands and generic view_image."""

import hashlib
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_pdf_skill_preserves_and_loads_the_complete_upstream_plugin():
    from vestry.orchestrator.tool_runtime_context import (
        ToolRuntimeState,
        reset_active_tool_runtime_state,
        set_active_tool_runtime_state,
    )
    from vestry.runtime.skills.skill_tool import skill_tool_handler

    folder = Path(__file__).parents[2] / "vestry/runtime/skills/library/pdf"
    digest = hashlib.sha256((folder / "upstream.md").read_bytes()).hexdigest()
    assert digest == "a6e20f4ae66364a06d577dd51e0ce66ee2ef955be129cbe195e0a27f403daaf8"
    assert digest in (folder / "SOURCE.md").read_text()
    token = set_active_tool_runtime_state(ToolRuntimeState())
    try:
        entry = await skill_tool_handler({"skill": "pdf"})
        resource = await skill_tool_handler({"skill": "pdf", "resource": "upstream.md"})
    finally:
        reset_active_tool_runtime_state(token)
    assert "upstream.md" in entry["available_resources"]
    assert "Fill And Validate AcroForms" in resource["protocol_markdown"]
    assert "Additional Citation Guidance" in resource["protocol_markdown"]
