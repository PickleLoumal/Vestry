from __future__ import annotations

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from vestry.analysis_runtime import (
    AnalysisExecutionPolicy,
    AnalysisWorkspaceService,
    ResolvedNativeSandbox,
    analysis_session_scope_id,
)
from vestry.analysis_runtime.workspace_store import (
    AnalysisWorkspaceError,
    AnalysisWorkspaceStore,
)
from vestry.presentation.routers.agents import (
    _canonical_chat_input_items,
    _execute_ws_request,
)
from vestry.presentation.schemas.ws import (
    FileUserInputModel,
    ThreadForkParamsModel,
    ThreadForkRequestModel,
)
from vestry.runtime.chat_turn_control import InMemoryChatTurnControl
from vestry.runtime.durable_intent import IntentFrontierCheckpoint
from vestry.runtime.session_actor import SessionActor, ThreadForkOp


def stage(store, scope, name, *, committed=False, path=None):
    binding = store.stage_session_data_file(
        scope,
        source_id=f"attachment:{name}",
        relative_path=path or f"attachments/{name}.txt",
        media_type="text/plain",
        handle=BytesIO(name.encode()),
        metadata={"kind": "chat_file", "name": f"{name}.txt"},
    )
    if committed:
        store.commit_staged_session_data_files(
            scope, source_ids=frozenset({binding.source_id})
        )
    return binding


def snapshot(root: Path):
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def test_fork_publishes_selected_draft_and_history_without_source_mutation(tmp_path):
    store = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())
    stage(store, "source", "retained", committed=True)
    stage(store, "source", "edited", committed=True)
    stage(store, "source", "later", committed=True)
    stage(store, "source", "draft")
    stage(store, "source", "unselected-draft")
    before = snapshot(tmp_path / "source")

    result = store.clone_session_data_files(
        source_session_scope_id="source",
        target_session_scope_id="fork",
        source_ids=frozenset({"attachment:retained"}),
        selected_source_ids=frozenset(
            {"attachment:retained", "attachment:edited", "attachment:draft"}
        ),
    )

    assert {binding.source_id for binding in result} == {
        "attachment:retained",
        "attachment:edited",
        "attachment:draft",
    }
    assert snapshot(tmp_path / "source") == before
    assert store.session_data_binding("fork", "attachment:later") is None
    assert store.session_data_binding("fork", "attachment:unselected-draft") is None
    assert not (tmp_path / "fork" / "staging").exists()
    assert (
        store.commit_staged_session_data_files(
            "fork", source_ids=frozenset({"attachment:draft"})
        )
        == ()
    )


@pytest.mark.parametrize("missing_history", [False, True])
def test_fork_cannot_resolve_history_from_staging_or_unknown_selected_ids(
    tmp_path, missing_history
):
    store = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())
    stage(store, "source", "draft")
    stage(store, "other-session", "foreign", committed=True)
    before = snapshot(tmp_path)
    with pytest.raises(AnalysisWorkspaceError, match="missing sources"):
        store.clone_session_data_files(
            source_session_scope_id="source",
            target_session_scope_id="fork",
            source_ids=frozenset({"attachment:draft"})
            if missing_history
            else frozenset(),
            selected_source_ids=frozenset(
                {"attachment:draft" if missing_history else "attachment:foreign"}
            ),
        )
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "fork").exists()


@pytest.mark.parametrize("failure", ["path-collision", "tampered-content", "copy"])
def test_fork_failure_after_retained_copy_leaves_no_partial_target(
    tmp_path, monkeypatch, failure
):
    store = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())
    stage(store, "source", "retained", committed=True)
    draft = stage(
        store,
        "source",
        "draft",
        path="attachments/retained.txt" if failure == "path-collision" else None,
    )
    if failure == "tampered-content":
        path = tmp_path / "source" / "staging" / draft.relative_path
        path.chmod(0o600)
        path.write_bytes(b"changed")
    if failure == "copy":
        import os

        original_link = os.link

        def fail_staged_link(source, target):
            if "staging" in Path(source).parts:
                raise OSError("staged copy failed")
            original_link(source, target)

        monkeypatch.setattr(os, "link", fail_staged_link)
    before = snapshot(tmp_path / "source")
    with pytest.raises((AnalysisWorkspaceError, OSError)):
        store.clone_session_data_files(
            source_session_scope_id="source",
            target_session_scope_id="fork",
            source_ids=frozenset({"attachment:retained"}),
            selected_source_ids=frozenset({"attachment:draft"}),
        )
    assert not (tmp_path / "fork").exists()
    assert not list(tmp_path.glob(".clone-*"))
    assert snapshot(tmp_path / "source") == before


@pytest.mark.asyncio
async def test_edit_before_first_turn_preserves_selected_files_for_next_admission(
    tmp_path,
):
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )

    def no_process(*_args):
        raise AssertionError("fork must not launch an analysis process")

    await service.initialize(ResolvedNativeSandbox(builder=no_process))
    owner = "owner"
    source_scope = analysis_session_scope_id(owner_id=owner, session_id="source")
    edited = stage(service.store, source_scope, "edited", committed=True)
    draft = stage(service.store, source_scope, "draft")
    stage(service.store, source_scope, "private-draft")
    control = InMemoryChatTurnControl(
        intent_store=AsyncMock(admit=AsyncMock(return_value=True)), event_store=object()
    )
    await control.admit_start(
        checkpoint=IntentFrontierCheckpoint(
            phase="admitted",
            run_id="edited-turn",
            session_id="source",
            user_id=owner,
            actor=owner,
            query="original",
            provider="glm",
            provider_model="glm-5.2",
            runtime_metadata={},
            frontier_index=0,
        ),
        lease_id="lease",
        kind="regular",
        client_user_message_id="original-input",
        input_items=({"type": "file", "sourceId": edited.source_id},),
        thread_metadata={},
    )
    actor = SessionActor(
        "source",
        owner_user_id=owner,
        coordinator=object(),
        event_store=object(),
        attachment_workspace=service,
        turn_control=control,
    )
    before = snapshot(tmp_path / source_scope)
    try:
        result = await actor._dispatch(
            ThreadForkOp(
                kind="thread/fork",
                actor=owner,
                new_thread_id="fork",
                metadata={},
                before_turn_id="edited-turn",
                attachment_source_ids=frozenset({edited.source_id, draft.source_id}),
            )
        )
        assert result["fork"].turns == ()
        inputs = [
            FileUserInputModel(
                id=binding.source_id.removeprefix("attachment:"),
                name=binding.metadata["name"],
                mediaType=binding.media_type,
                sourceId=binding.source_id,
                relativePath=binding.relative_path,
                sha256=binding.sha256,
                byteLength=binding.byte_length,
                contentHref="/old-source-url",
            )
            for binding in (edited, draft)
        ]
        canonical = await _canonical_chat_input_items(
            inputs, (), actor=owner, session_id="fork", workspace_service=service
        )
        assert {item["sourceId"] for item in canonical} == {
            edited.source_id,
            draft.source_id,
        }
        assert snapshot(tmp_path / source_scope) == before
        assert (
            await service.session_data_binding(
                owner_id=owner, session_id="fork", source_id="attachment:private-draft"
            )
            is None
        )

        with pytest.raises(PermissionError, match="owner mismatch"):
            await actor._dispatch(
                ThreadForkOp(
                    kind="thread/fork",
                    actor="other-owner",
                    new_thread_id="forbidden",
                    metadata={},
                    attachment_source_ids=frozenset({draft.source_id}),
                )
            )
        with pytest.raises(AnalysisWorkspaceError, match="missing sources"):
            await service.clone_session_data_files(
                owner_id="other-owner",
                source_session_id="source",
                target_session_id="forbidden",
                source_ids=frozenset(),
                selected_source_ids=frozenset({draft.source_id}),
            )
    finally:
        await service.aclose()


def test_fork_attachment_extension_is_optional_and_validates_source_ids():
    assert ThreadForkParamsModel(threadId="source").attachment_source_ids == []
    assert ThreadForkParamsModel(
        threadId="source", attachmentSourceIds=["attachment:statement"]
    ).attachment_source_ids == ["attachment:statement"]
    for value in ([""], ["attachment:"], ["other:source"], ["a" * 129], [1]):
        with pytest.raises(ValidationError):
            ThreadForkParamsModel(threadId="source", attachmentSourceIds=value)


@pytest.mark.asyncio
async def test_fork_wire_routes_selected_attachments_to_the_owned_actor():
    thread_id = "00000000-0000-4000-8000-000000000001"
    stop = RuntimeError("admission result")
    actor = SimpleNamespace(
        thread_runtime_config=AsyncMock(return_value={}),
        submit=AsyncMock(return_value=SimpleNamespace(error=stop)),
    )
    request = ThreadForkRequestModel.model_validate(
        {
            "id": "fork-edit",
            "method": "thread/fork",
            "params": {
                "threadId": thread_id,
                "beforeTurnId": "turn-edited",
                "attachmentSourceIds": ["attachment:draft", "attachment:draft"],
            },
        }
    )
    with pytest.raises(RuntimeError, match="admission result"):
        await _execute_ws_request(actor, request, actor="owner", thread_id=thread_id)
    op = actor.submit.call_args.args[0]
    assert op.actor == "owner"
    assert op.before_turn_id == "turn-edited"
    assert op.attachment_source_ids == frozenset({"attachment:draft"})
