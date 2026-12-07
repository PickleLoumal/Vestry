from __future__ import annotations

import base64
import io
import json
import shutil

import pytest
import pytest_asyncio
from PIL import Image, UnidentifiedImageError

from vestry.analysis_runtime import (
    AnalysisExecutionPolicy,
    AnalysisWorkspaceError,
    AnalysisWorkspaceService,
    ResolvedNativeSandbox,
)
from vestry.analysis_runtime.images import ViewImageRequest, prepare_image
from vestry.orchestrator.tools.analysis_workspace import analysis_workspace_scope
from vestry.orchestrator.tools.view_image import view_image_model_view


@pytest.fixture
def scope():
    return analysis_workspace_scope(owner_id="owner", session_id="chat", ledger_id=None)


@pytest_asyncio.fixture
async def service(tmp_path):
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    def no_process(*_args):
        raise AssertionError("view_image must not launch an analysis process")

    await service.initialize(ResolvedNativeSandbox(builder=no_process))
    try:
        yield service
    finally:
        await service.aclose()


def image_bytes(format="PNG"):
    content = io.BytesIO()
    Image.new("RGB", (13, 17), color="white").save(content, format=format)
    return content.getvalue()


async def upload(service, content, *, source_id="attachment:image"):
    binding = await service.stage_session_data_file(
        owner_id="owner",
        session_id="chat",
        source_id=source_id,
        relative_path=f"attachments/{source_id.split(':')[-1]}",
        media_type="application/octet-stream",
        handle=io.BytesIO(content),
        metadata={"kind": "chat_file"},
    )
    await service.commit_staged_session_data_files(
        owner_id="owner", session_id="chat", source_ids=frozenset({source_id})
    )
    return binding


def test_request_selects_one_input():
    for request in ({}, {"path": "image.png", "source_id": "attachment:image"}):
        with pytest.raises(ValueError, match="exactly one"):
            ViewImageRequest.model_validate(request)


def test_eager_decode_and_normalization():
    raw = image_bytes()
    assert prepare_image(raw) == (raw, "image/png", 13, 17)
    normalized, media_type, width, height = prepare_image(image_bytes("BMP"))
    assert normalized.startswith(b"\x89PNG")
    assert (media_type, width, height) == ("image/png", 13, 17)
    # A valid header with truncated pixel data must fail before tool success.
    with pytest.raises(OSError):
        prepare_image(raw[:45])


@pytest.mark.asyncio
async def test_upload_prepared_once_and_replays_without_source_decode(
    service, scope, monkeypatch
):
    raw = image_bytes()
    binding = await upload(service, raw)
    result = await service.view_image(
        owner_id="owner",
        session_id="chat",
        workspace_scope=scope,
        request={"source_id": binding.source_id, "detail": "original"},
    )
    reference = result["image"]
    assert (reference["width"], reference["height"]) == (13, 17)
    assert reference["media_type"] == "image/png"
    stored = await service.session_data_file(
        owner_id="owner", session_id="chat", source_id=reference["source_id"]
    )
    assert stored.metadata["origin_source_id"] == binding.source_id
    projected = view_image_model_view(result)
    assert "base64" not in json.dumps(projected)
    assert projected["tool_image_views"][0]["detail"] == "original"
    monkeypatch.setattr(
        Image, "open", lambda *_args, **_kwargs: pytest.fail("history re-decoded image")
    )
    for _ in range(2):
        url = await service.provider_image_data_url(
            owner_id="owner",
            session_id="chat",
            **{
                key: reference[key]
                for key in ("source_id", "sha256", "byte_length", "media_type")
            },
        )
        assert base64.b64decode(url.split(",", 1)[1]) == raw
    with pytest.raises(AnalysisWorkspaceError, match="identity changed"):
        await service.provider_image_data_url(
            owner_id="owner",
            session_id="chat",
            source_id=reference["source_id"],
            sha256="0" * 64,
            byte_length=reference["byte_length"],
            media_type="image/png",
        )


@pytest.mark.asyncio
async def test_cited_image_opens_the_exact_bytes_seen_by_the_model(service, scope):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from fastapi import HTTPException
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.verification import check_citation_draft
    from vestry.presentation.routers.agents import read_chat_attachment_content
    from vestry.runtime.loop.source_evidence import capture_image_citation

    raw = image_bytes()
    original = await upload(service, raw)
    viewed = await service.view_image(
        owner_id="owner",
        session_id="chat",
        workspace_scope=scope,
        request={"source_id": original.source_id},
    )
    (view,) = view_image_model_view(viewed)["tool_image_views"]
    run = AttributionRun.open(run_id="image-run", session_id="chat")
    marker = await capture_image_citation(
        view,
        run=run,
        user_id="owner",
        ledger_id=None,
        snapshot_sink=AsyncMock(),
        publish=Mock(),
    )
    report = check_citation_draft(
        f"The image shows a white rectangle. {marker}", run.freeze()
    )
    assert report["checked_citation_groups"] == 1
    assert report["status"] == "passed", report
    (item,) = run.freeze().evidence
    file = item.metadata["image_attachment"]
    route_id = file["contentHref"].split("/")[-2]
    response = await read_chat_attachment_content(
        "chat", route_id, SimpleNamespace(actor="owner"), service
    )
    assert response.headers["etag"] == f'"{original.sha256}"'
    assert b"".join([part async for part in response.body_iterator]) == raw
    with pytest.raises(HTTPException) as denied:
        await read_chat_attachment_content(
            "chat", route_id, SimpleNamespace(actor="another"), service
        )
    assert denied.value.status_code == 404


@pytest.mark.asyncio
async def test_invalid_image_creates_no_success_reference(service, scope):
    await upload(service, b"damaged image")
    before, _ = await service.session_file_catalog(owner_id="owner", session_id="chat")
    with pytest.raises(UnidentifiedImageError):
        await service.view_image(
            owner_id="owner",
            session_id="chat",
            workspace_scope=scope,
            request={"source_id": "attachment:image"},
        )
    after, _ = await service.session_file_catalog(owner_id="owner", session_id="chat")
    assert after == before


@pytest.mark.asyncio
async def test_owned_workspace_path_and_durable_image(service, scope, tmp_path):
    layout, _, _ = service.store.prepare(scope, execution_id="exec_test", data_files=())
    raw = image_bytes()
    (layout.work_dir / "page.png").write_bytes(raw)
    for path in ("page.png", str(layout.work_dir / "page.png")):
        result = await service.view_image(
            owner_id="owner",
            session_id="chat",
            workspace_scope=scope,
            request={"path": path},
        )
        assert result["image"]["sha256"]
    outside = tmp_path / "outside.png"
    outside.write_bytes(raw)
    (layout.work_dir / "escape.png").symlink_to(outside)
    for path in (str(outside), "../../outside.png", "escape.png"):
        with pytest.raises(AnalysisWorkspaceError, match="escapes"):
            await service.view_image(
                owner_id="owner",
                session_id="chat",
                workspace_scope=scope,
                request={"path": path},
            )
    shutil.rmtree(layout.root)
    reference = result["image"]
    url = await service.provider_image_data_url(
        owner_id="owner",
        session_id="chat",
        **{
            key: reference[key]
            for key in ("source_id", "sha256", "byte_length", "media_type")
        },
    )
    assert base64.b64decode(url.split(",", 1)[1]) == raw


@pytest.mark.asyncio
async def test_source_and_workspace_owner_are_enforced(service, scope):
    await upload(service, image_bytes())
    other_scope = analysis_workspace_scope(
        owner_id="other", session_id="chat", ledger_id=None
    )
    with pytest.raises(FileNotFoundError):
        await service.view_image(
            owner_id="other",
            session_id="chat",
            workspace_scope=other_scope,
            request={"source_id": "attachment:image"},
        )
    with pytest.raises(AnalysisWorkspaceError, match="another session"):
        await service.view_image(
            owner_id="other",
            session_id="chat",
            workspace_scope=scope,
            request={"path": "page.png"},
        )
