import hashlib
import io
import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook
from pydantic import ValidationError

from vestry.analysis_runtime import (
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceService,
    ResolvedNativeSandbox,
    resolve_native_analysis_sandbox,
)
from vestry.analysis_runtime.sdk.spreadsheet_client import executable, recalculate
from vestry.analysis_runtime.spreadsheets import (
    SpreadsheetRequest,
    SpreadsheetResult,
    read_spreadsheet,
)
from vestry.attribution.tool_evidence import materialize_observations
from vestry.orchestrator.tools.analysis_workspace import analysis_workspace_scope
from vestry.orchestrator.tools.spreadsheets import (
    spreadsheet_evidence,
    spreadsheet_model_view,
)


@pytest.fixture
def workbook_bytes():
    book = Workbook()
    sheet = book.active
    sheet.title = "Plan 中文"
    sheet.append(["Amount", "Date", "Calculation", "Flag"])
    sheet.append([12.5, datetime(2026, 1, 2), "=A2*2", False])
    sheet["A2"].number_format = "#,##0.00"
    sheet["A3"] = "#DIV/0!"
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


def test_read_preserves_cell_types_formulas_and_missing_cache(workbook_bytes):
    request = SpreadsheetRequest(
        source_id="test", action="read", sheet="Plan 中文", range="A1:D3"
    )
    result = read_spreadsheet(workbook_bytes, "plan.xlsx", request)
    assert SpreadsheetResult.model_validate(result)
    cells = {cell["address"]: cell for cell in result["cells"]}
    assert cells["A2"]["value"] == 12.5
    assert cells["B2"]["value"].startswith("2026-01-02")
    assert cells["D2"]["value"] is False
    assert cells["C2"]["formula"] == "=A2*2"
    assert cells["C2"]["value"] is None
    assert cells["C2"]["value_origin"] == "missing_formula_cache"
    assert cells["A3"]["datatype"] == "e"
    assert "B3" not in cells
    assert result["source_sha256"] == hashlib.sha256(workbook_bytes).hexdigest()
    evidence = spreadsheet_evidence(result)
    assert not any(item.locator == "cells.6.value" for item in evidence)
    materialized = materialize_observations(evidence)
    assert materialized and materialized[0].source == "document"
    original = json.dumps(result, sort_keys=True)
    spreadsheet_model_view(result)
    assert json.dumps(result, sort_keys=True) == original


@pytest.mark.parametrize("bounds", ["A:A", "A0:A1", "B2:A1", "A1:ZZ1000", "A1:XFE1"])
def test_invalid_or_unbounded_ranges_are_rejected(bounds):
    with pytest.raises(ValidationError):
        SpreadsheetRequest(source_id="test", action="read", sheet="Plan", range=bounds)


def test_inspection_and_bounded_search_do_not_claim_full_coverage(workbook_bytes):
    result = read_spreadsheet(
        workbook_bytes, "plan.xlsx", SpreadsheetRequest(source_id="test")
    )
    assert result["sheets"][0]["name"] == "Plan 中文"
    found = read_spreadsheet(
        workbook_bytes,
        "plan.xlsx",
        SpreadsheetRequest(
            source_id="test",
            action="search",
            sheet="Plan 中文",
            range="A1:D3",
            query="a",
            max_matches=1,
        ),
    )
    assert found["truncated"] and len(found["cells"]) == 1
    assert found["range"] == "A1:D3"
    with pytest.raises(ValueError, match="Unknown sheet"):
        read_spreadsheet(
            workbook_bytes,
            "plan.xlsx",
            SpreadsheetRequest(source_id="test", action="read", sheet="Absent"),
        )


@pytest.mark.parametrize(
    ("query", "count", "truncated"), [("absent", 0, False), ("a", 1, True)]
)
def test_search_activity_projects_only_receipt_and_keeps_cell_evidence(
    workbook_bytes, query, count, truncated
):
    from vestry.orchestrator.tools.spreadsheets import make_spreadsheet_tool
    from vestry.orchestrator.tool_result_store import project_tool_event_output

    output = read_spreadsheet(
        workbook_bytes,
        "plan.xlsx",
        SpreadsheetRequest(
            source_id="owned",
            action="search",
            sheet="Plan 中文",
            range="A1:D3",
            query=query,
            max_matches=1,
        ),
    )
    observations = spreadsheet_evidence(output)
    receipt = project_tool_event_output(
        output, make_spreadsheet_tool(None), has_canonical_output=True
    )
    assert receipt == {
        "source_id": "owned",
        "name": "plan.xlsx",
        "action": "search",
        "sheet": "Plan 中文",
        "range": "A1:D3",
        "query": query,
        "cell_count": count,
        "truncated": truncated,
    }
    assert len(output["cells"]) == len(observations) == count
    assert all(
        obs.metadata["source_sha256"] == output["source_sha256"] for obs in observations
    )


def test_conversion_never_overwrites_original(tmp_path):
    source = tmp_path / "source.xlsx"
    book = Workbook()
    book.save(source)
    original = source.read_bytes()
    with pytest.raises(FileExistsError):
        recalculate(source, tmp_path)
    assert source.read_bytes() == original


@pytest.mark.asyncio
async def test_uploaded_workbook_is_owned_by_actor_and_session(
    tmp_path, workbook_bytes
):
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    def no_process(*_args):
        raise AssertionError("reading workbook cells must not launch a process")

    await service.initialize(ResolvedNativeSandbox(builder=no_process))
    try:
        binding = await service.stage_session_data_file(
            owner_id="owner",
            session_id="chat",
            source_id="attachment:sheet",
            relative_path="attachments/plan.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            handle=io.BytesIO(workbook_bytes),
            metadata={"kind": "chat_file", "name": "plan.xlsx"},
        )
        await service.commit_staged_session_data_files(
            owner_id="owner",
            session_id="chat",
            source_ids=frozenset({binding.source_id}),
        )
        request = {"source_id": binding.source_id}
        result = await service.read_spreadsheet(
            owner_id="owner", session_id="chat", request=request
        )
        assert result["source_sha256"] == binding.sha256
        for owner, session in [("other", "chat"), ("owner", "other")]:
            with pytest.raises(FileNotFoundError):
                await service.read_spreadsheet(
                    owner_id=owner, session_id=session, request=request
                )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_real_native_sandbox_recalculates_edits_renders_and_publishes(tmp_path):
    try:
        executable()
    except RuntimeError:
        pytest.skip("LibreOffice must be installed for native spreadsheet acceptance")
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    scope = analysis_workspace_scope(
        owner_id="owner", session_id="chat", ledger_id=None
    )
    source = Path("vestry/analysis_runtime/spreadsheets_smoke.py").read_text()
    code = source.partition('if __name__ == "__main__":')[0].replace(
        "from vestry.analysis_runtime.sdk.spreadsheet_client", "from spreadsheet_client"
    )
    code += """
import os
outputs=Path(os.environ['VESTRY_OUTPUTS_DIR'])
result=smoke(outputs)
import pypdfium2 as pdfium
with pdfium.PdfDocument(outputs/'final/budget.pdf') as document:
    page = document[1]
    bitmap = page.render(scale=2)
    bitmap.to_pil().save(outputs/'final/preview.png')
    bitmap.close()
    page.close()
Path(os.environ['VESTRY_RESULTS_PATH']).write_text(json.dumps({'artifacts':[
    {'artifact_id':'workbook','relative_path':'final/budget.xlsx','mime_type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'},
    {'artifact_id':'preview','relative_path':'final/budget.pdf','mime_type':'application/pdf'},
    {'artifact_id':'preview-image','relative_path':'final/preview.png','mime_type':'image/png'}
]}))
print(json.dumps(result))
"""
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                yield_time_ms=10000,
                command="python - <<'PY'\n" + code + "\nPY",
            )
        )
        from vestry.analysis_runtime import AnalysisWriteRequest

        while result.status == "running":
            result = await service.analysis_write(
                AnalysisWriteRequest(
                    workspace_scope=scope,
                    session_id=result.session_id,
                    yield_time_ms=10000,
                )
            )
        assert result.status == "succeeded", result.stderr.text
        assert len(result.artifacts) == 3
        workbook_id = f"artifact:{result.execution_id}:workbook"
        # Published artifacts and evidence remain available after execution cleanup.
        shutil.rmtree(tmp_path / scope.workspace_id)
        read = await service.read_spreadsheet(
            owner_id="owner",
            session_id="chat",
            request={
                "source_id": workbook_id,
                "action": "read",
                "sheet": "Summary",
                "range": "B3:B3",
            },
        )
        assert read["cells"][0]["value"] == 100
        assert read["cells"][0]["value_origin"] == "formula_cache"
        preview = await service.view_image(
            owner_id="owner",
            session_id="chat",
            workspace_scope=scope,
            request={"source_id": f"artifact:{result.execution_id}:preview-image"},
        )
        image = await service.provider_image_data_url(
            owner_id="owner",
            session_id="chat",
            **{
                key: preview["image"][key]
                for key in ("source_id", "sha256", "byte_length", "media_type")
            },
        )
        assert image.startswith("data:image/png;base64,")
        with pytest.raises(FileNotFoundError):
            await service.read_spreadsheet(
                owner_id="owner", session_id="other", request={"source_id": workbook_id}
            )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_skill_entry_and_companions_are_discoverable():
    from vestry.orchestrator.tool_runtime_context import (
        ToolRuntimeState,
        reset_active_tool_runtime_state,
        set_active_tool_runtime_state,
    )
    from vestry.runtime.skills.skill_tool import skill_tool_handler

    token = set_active_tool_runtime_state(ToolRuntimeState())
    try:
        entry = await skill_tool_handler({"skill": "spreadsheets"})
        assert {
            "workflow.md",
            "python-api.md",
            "style.md",
            "domains.md",
            "capabilities.md",
        } <= set(entry["available_resources"])
        assert "# Spreadsheet workflow" not in entry["protocol_markdown"]
        companion = await skill_tool_handler(
            {"skill": "spreadsheets", "resource": "workflow.md"}
        )
        assert "# Spreadsheet workflow" in companion["protocol_markdown"]
    finally:
        reset_active_tool_runtime_state(token)


@pytest.mark.asyncio
async def test_private_calc_ipc_does_not_open_tcp_or_shared_socket_access(tmp_path):
    import sys

    if sys.platform != "darwin":
        pytest.skip("Seatbelt-specific IPC boundary")
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=analysis_workspace_scope(
                    owner_id="owner", session_id="ipc", ledger_id=None
                ),
                yield_time_ms=10000,
                command="""python - <<'INNER'
import os, socket, tempfile
# Relative paths stay below the already-owned TMPDIR and fit sun_path.
os.chdir(os.environ['TMPDIR'])
with socket.socket(socket.AF_UNIX) as server:
    server.bind('private.sock'); server.listen(1)
    with socket.socket(socket.AF_UNIX) as client:
        client.connect('private.sock')
        connection, _ = server.accept()
        connection.close()
for family, address in [(socket.AF_INET, ('127.0.0.1', 0)),
                        (socket.AF_UNIX, '/tmp/vestry-forbidden-ipc.sock')]:
    with socket.socket(family) as forbidden:
        try:
            forbidden.bind(address)
        except PermissionError:
            pass
        else:
            raise AssertionError('sandbox allowed an external socket bind')
print('private IPC only')
INNER""",
            )
        )
        assert result.status == "succeeded", result.stderr.text
        assert "private IPC only" in result.stdout.text
    finally:
        await service.aclose()
