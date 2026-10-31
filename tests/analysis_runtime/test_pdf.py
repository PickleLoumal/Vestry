from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import shutil
from pathlib import Path

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

from vestry.analysis_runtime import (
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceError,
    AnalysisWorkspaceService,
    resolve_native_analysis_sandbox,
)
from vestry.analysis_runtime.pdf import PdfRequest, PdfResult, read_pdf, render_page
from vestry.attribution.tool_evidence import materialize_observations
from vestry.orchestrator.tools.analysis_workspace import analysis_workspace_scope
from vestry.orchestrator.tools.pdf import pdf_evidence, pdf_model_view
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import AgentTurnExecutor
from vestry.runtime.transcript_items import (
    ModelFunctionCallOutputItem,
    provider_input_from_response_items,
)


@pytest.fixture
def document():
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(400, 500))
    pdf.bookmarkPage("statement")
    pdf.addOutlineEntry("Statement", "statement")
    pdf.setFont("Helvetica", 16)
    pdf.drawString(35, 460, "Account statement - HKD")
    table = Table(
        [
            ["Date", "Description", "Amount (HKD)"],
            ["2026-10-01", "Coffee", "18.50"],
            ["2026-10-02", "Refund", "-5.25"],
            ["", "Total", "13.25"],
        ],
        colWidths=[90, 110, 120],
        rowHeights=30,
    )
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    table.wrap(320, 150)
    table.drawOn(pdf, 35, 270)
    pdf.drawString(35, 80, "Footnote: pending payments excluded.")
    pdf.showPage()
    pdf.drawString(35, 450, "Statement continued - exchange rates")
    pdf.drawString(35, 410, "Statement statement")
    pdf.save()
    return output.getvalue()


def request(**kwargs):
    return PdfRequest(source_id="attachment:statement", **kwargs)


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


def test_native_text_table_outline_and_search_continuation(document):
    inspected = read_pdf(document, "statement.pdf", request(action="inspect"))
    assert inspected["page_count"] == 2
    assert inspected["outline"][0]["page"] == 1
    extracted = read_pdf(document, "statement.pdf", request(ocr="never"))
    assert extracted["next_page"] == 2
    assert "pending payments excluded" in extracted["pages"][0]["text"]
    assert "pending payments  excluded" in extracted["pages"][0]["layout_text"]
    rows = extracted["pages"][0]["tables"][0]["rows"]
    assert rows[2] == ["2026-10-02", "Refund", "-5.25"]
    assert rows[3][-1] == "13.25"
    assert extracted["source_sha256"] == hashlib.sha256(document).hexdigest()
    observations = pdf_evidence(extracted)
    assert observations[0].metadata["page"] == 1
    assert materialize_observations(observations)[0].source == "document"
    found = read_pdf(
        document,
        "statement.pdf",
        request(action="search", query="statement", max_matches=1, ocr="never"),
    )
    assert found["next_page"] == 2
    next_result = read_pdf(
        document,
        "statement.pdf",
        request(
            action="search", query="statement", start_page=2, max_matches=1, ocr="never"
        ),
    )
    assert len(next_result["matches"]) == 3
    assert next_result["next_page"] is None
    assert PdfResult.model_validate(extracted)
    phrase = read_pdf(
        document,
        "statement.pdf",
        request(action="search", query="pending payments excluded", ocr="never"),
    )
    assert len(phrase["matches"]) == 1


def test_projection_does_not_mutate_persisted_page_references(document):
    original = read_pdf(document, "statement.pdf", request(action="view"))
    serialized = json.dumps(original, sort_keys=True)
    projected = pdf_model_view(original)
    assert projected["pdf_page_views"] == original["page_views"]
    assert json.dumps(original, sort_keys=True) == serialized


def test_out_of_range_crop_encryption_and_malformed(document):
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import PdfReadError

    with pytest.raises(ValueError, match="out of range"):
        read_pdf(document, "statement.pdf", request(start_page=3))
    with pytest.raises(ValueError):
        read_pdf(document, "statement.pdf", request(crop=[0, 0, 900, 900]))
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(document)))
    writer.encrypt("secret")
    output = io.BytesIO()
    writer.write(output)
    with pytest.raises(ValueError, match="password protected"):
        read_pdf(output.getvalue(), "locked.pdf", request())
    with pytest.raises(PdfReadError):
        read_pdf(b"not a PDF", "bad.pdf", request())


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="Poppler required")
def test_render_crop_has_exact_dimensions_and_source_pixels(document):
    rendered = render_page(document, page=1, dpi=144)
    cropped = render_page(document, page=1, dpi=144, crop=[35, 80, 355, 230])
    with (
        Image.open(io.BytesIO(base64.b64decode(rendered.split(",", 1)[1]))) as full,
        Image.open(io.BytesIO(base64.b64decode(cropped.split(",", 1)[1]))) as crop,
    ):
        assert full.size == (800, 1000)
        assert crop.size == (640, 300)
        assert crop.tobytes() == full.crop((70, 160, 710, 460)).tobytes()


@pytest.mark.skipif(
    not shutil.which("tesseract") or not shutil.which("pdftoppm"),
    reason="OCR engines required",
)
def test_scanned_table_ocr_preserves_numbers_and_boxes(document):
    png = base64.b64decode(render_page(document, page=1, dpi=300).split(",", 1)[1])
    scanned = io.BytesIO()
    pdf = canvas.Canvas(scanned, pagesize=(400, 500))
    pdf.drawImage(ImageReader(io.BytesIO(png)), 0, 0, width=400, height=500)
    pdf.save()
    result = read_pdf(scanned.getvalue(), "scan.pdf", request(languages="eng"))
    page = result["pages"][0]
    assert page["extraction"] == "ocr"
    assert page["ocr_status"] == "completed"
    assert "13.25" in page["text"]
    assert any(
        word["text"] == "18.50" and word["bbox"][0] > 200 for word in page["words"]
    )
    assert page["tables"] and page["tables"][0]["method"] == "ocr_text"
    assert result["warnings"] == []
    found = read_pdf(
        scanned.getvalue(),
        "scan.pdf",
        request(action="search", query="13.25", languages="eng"),
    )
    assert pdf_evidence(found)[0].metadata["ocr_is_unverified_transcription"] is True


def test_missing_ocr_is_explicit_and_never_means_empty(document, monkeypatch):
    import vestry.analysis_runtime.pdf as module

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("missing test engine")

    monkeypatch.setattr(module, "_ocr", unavailable)
    result = read_pdf(document, "test.pdf", request(ocr="always"))
    assert result["pages"][0]["ocr_status"] == "unavailable"
    assert "Account statement" in result["pages"][0]["text"]
    assert "missing test engine" in result["warnings"][0]


@pytest.mark.asyncio
async def test_owned_upload_and_provider_replay_keep_images_out_of_transcript(
    tmp_path, document
):
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        binding = await service.stage_session_data_file(
            owner_id="owner",
            session_id="chat",
            source_id="attachment:statement",
            relative_path="attachments/statement.pdf",
            media_type="application/pdf",
            handle=io.BytesIO(document),
            metadata={"kind": "chat_file", "name": "statement.pdf"},
        )
        await service.commit_staged_session_data_files(
            owner_id="owner",
            session_id="chat",
            source_ids=frozenset({binding.source_id}),
        )
        raw = await service.read_pdf(
            owner_id="owner",
            session_id="chat",
            request=request(action="view").model_dump(),
        )
        view = raw["page_views"][0]
        model = pdf_model_view(raw)
        canonical = ModelFunctionCallOutputItem(
            call_id="pdf-call", output=json.dumps(model)
        )
        restored = ModelFunctionCallOutputItem.model_validate_json(
            canonical.model_dump_json()
        )
        assert "base64" not in restored.output
        inputs = provider_input_from_response_items([restored])
        context = TurnContextSnapshot.from_chat_stream(
            run_id="run",
            query="Read PDF",
            session_id="chat",
            provider="deepseek",
            provider_model="deepseek-v4-flash-vision-exp",
            actor="owner",
        )
        executor = object.__new__(AgentTurnExecutor)
        executor._provider_image_projector = service
        live = await executor._materialize_provider_images(inputs, context)
        replay = await executor._materialize_provider_images(inputs, context)
        assert live == replay
        assert live[1]["content"][1]["image_url"].startswith("data:image/png;base64,")
        assert "base64" not in json.dumps(inputs)
        with pytest.raises(FileNotFoundError):
            await service.read_pdf(
                owner_id="other", session_id="chat", request=request().model_dump()
            )
        with pytest.raises(AnalysisWorkspaceError, match="identity changed"):
            await service.provider_pdf_page_data_url(
                owner_id="owner", session_id="chat", view={**view, "sha256": "0" * 64}
            )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_generated_pdf_is_readable_after_workspace_cleanup(tmp_path):
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    scope = analysis_workspace_scope(
        owner_id="owner", session_id="chat", ledger_id=None
    )
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                yield_time_ms=30000,
                command="""python - <<'PY'
import os, json
from pathlib import Path
from reportlab.pdfgen import canvas
from pypdf import PdfReader, PdfWriter
p=Path(os.environ['VESTRY_OUTPUTS_DIR'])/'report.pdf'
c=canvas.Canvas(str(p)); c.drawString(50,700,'Generated PDF report')
c.acroForm.textfield(name='amount', x=50, y=650, value='old')
c.showPage(); c.save()
writer=PdfWriter(); writer.clone_document_from_reader(PdfReader(p))
writer.reattach_fields()
writer.update_page_form_field_values(None, {'amount':'123.45'}, auto_regenerate=False)
with p.open('wb') as output: writer.write(output)
reader=PdfReader(p)
assert reader.get_fields()['amount']['/V'] == '123.45'
widget=reader.pages[0]['/Annots'][0].get_object()
assert widget['/V'] == '123.45' and widget['/AP']['/N']
Path(os.environ['VESTRY_RESULTS_PATH']).write_text(json.dumps({'artifacts':[{'artifact_id':'report','relative_path':'report.pdf','mime_type':'application/pdf'}]}))
PY""",
            )
        )
        assert result.status == "succeeded", result
        source_id = f"artifact:{result.execution_id}:report"
        shutil.rmtree(tmp_path / scope.workspace_id)
        read = await service.read_pdf(
            owner_id="owner",
            session_id="chat",
            request={"source_id": source_id, "ocr": "never"},
        )
        assert "Generated PDF report" in read["pages"][0]["text"]
        with pytest.raises(FileNotFoundError):
            await service.read_pdf(
                owner_id="owner",
                session_id="another-chat",
                request={"source_id": source_id},
            )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_pdf_evidence_survives_the_real_tool_wrapper(document):
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools.pdf import make_pdf_tool

    captured = []

    class Service:
        async def read_pdf(self, *, owner_id, session_id, request):
            assert (owner_id, session_id) == ("owner", "chat")
            return read_pdf(
                document, "statement.pdf", PdfRequest.model_validate(request)
            )

    async def persist(snapshot):
        captured.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    definition = make_pdf_tool(Service())
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={definition.name: definition.handler},
        tool_defs=(definition,),
        attribution_run=AttributionRun.open(run_id="run", session_id="chat"),
        intent_actor_id="owner",
        intent_user_id="owner",
        intent_session_id="chat",
        intent_run_id="run",
        snapshot_user_id="owner",
        source_snapshot_sink=persist,
    )[definition.name]
    outcome = await handler(request(ocr="never").model_dump(), call_id="pdf-call")
    assert outcome.succeeded, outcome.public_payload()
    payload = outcome.public_payload()
    projected = pdf_model_view(payload)
    assert projected["pages"][0]["text"]["citation_marker"].startswith("[cite:v")
    assert "Footnote" in projected["pages"][0]["text"]["value"]
    assert len(captured) == 1
    assert (
        captured[0].canonical_payload["source_sha256"]
        == hashlib.sha256(document).hexdigest()
    )
    assert captured[0].canonical_payload["pages"][0]["words"]


@pytest.mark.asyncio
async def test_parallel_pdf_tool_results_precede_images_on_all_wire_adapters():
    from vestry.infrastructure.clients.response_turn_adapter import (
        responses_input_to_gemini,
        responses_input_to_openai_chat,
    )

    view = {
        "source_id": "attachment:pdf",
        "sha256": "a" * 64,
        "byte_length": 10,
        "page": 1,
        "dpi": 180,
        "crop": None,
    }
    items = [
        {
            "type": "function_call",
            "call_id": "a",
            "name": "pdf_read",
            "arguments": "{}",
        },
        {
            "type": "function_call",
            "call_id": "b",
            "name": "pdf_read",
            "arguments": "{}",
        },
        {
            "type": "function_call_output",
            "call_id": "a",
            "output": json.dumps({"pdf_page_views": [view]}),
        },
        {"type": "function_call_output", "call_id": "b", "output": "{}"},
    ]

    class Projector:
        async def provider_pdf_page_data_url(self, **_kwargs):
            return "data:image/png;base64,aW1hZ2U="

    executor = object.__new__(AgentTurnExecutor)
    executor._provider_image_projector = Projector()
    context = TurnContextSnapshot.from_chat_stream(
        run_id="run",
        query="Read",
        session_id="chat",
        actor="owner",
        provider="deepseek",
        provider_model="deepseek-v4-flash-vision-exp",
    )
    projected = await executor._materialize_provider_images(items, context)
    assert [item.get("type") for item in projected[:4]] == [
        item["type"] for item in items
    ]
    chat = responses_input_to_openai_chat(projected)
    assert chat[-1]["content"][1]["type"] == "image_url"
    assert chat[-2]["role"] == "tool"
    _, gemini = responses_input_to_gemini(projected)
    assert gemini[-1]["parts"][-1]["inlineData"]["mimeType"] == "image/png"


@pytest.mark.asyncio
async def test_cancelling_pdf_work_terminates_its_native_process(tmp_path):
    import sys
    import threading

    from vestry.analysis_runtime.pdf import _run, run_pdf_work

    ready = tmp_path / "ready"
    stopped = threading.Event()

    def work():
        try:
            return _run(
                [
                    sys.executable,
                    "-c",
                    "from pathlib import Path; import time; "
                    f"Path({str(ready)!r}).touch(); time.sleep(60)",
                ]
            )
        finally:
            stopped.set()

    task = asyncio.create_task(run_pdf_work(work))
    for _ in range(100):
        if ready.exists():
            break
        await asyncio.sleep(0.02)
    assert ready.exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(stopped.wait, 2)
