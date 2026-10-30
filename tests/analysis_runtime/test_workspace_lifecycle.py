from __future__ import annotations

import asyncio
import json
import os
import time
from io import BytesIO

import pytest

from vestry.analysis_runtime import (
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceScope,
    AnalysisWorkspaceService,
    AnalysisWriteRequest,
    ProcessError,
    ResolvedNativeSandbox,
    analysis_session_scope_id,
    resolve_native_analysis_sandbox,
)
from vestry.analysis_runtime.workspace_store import AnalysisWorkspaceStore

_POLICY = AnalysisExecutionPolicy(terminate_grace_seconds=0.5)


@pytest.fixture(scope="module")
def native_sandbox() -> ResolvedNativeSandbox:
    return resolve_native_analysis_sandbox()


def _scope(name: str) -> AnalysisWorkspaceScope:
    return AnalysisWorkspaceScope(
        workspace_id=f"workspace-{name}",
        session_scope_id=f"session-{name}",
        ledger_scope_id=f"ledger-{name}",
    )


@pytest.mark.asyncio
async def test_projected_csv_and_workspace_state_survive_later_commands(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("persistent")
    projected = AnalysisDataFile.from_bytes(
        source_id="alipay-csv",
        relative_path="alipay.csv",
        media_type="text/csv",
        content=b"merchant,amount\nCoffee,18.5\nTaxi,62\n",
        metadata={"evidence_ids": ["ev-ledger"]},
    )
    first_command = r"""python - <<'PY'
import csv
import os
from decimal import Decimal
from pathlib import Path

data = Path(os.environ["VESTRY_DATA_DIR"])
rows = list(csv.DictReader((data / "alipay.csv").open()))
total = sum((Decimal(row["amount"]) for row in rows), Decimal("0"))
Path("normalized.json").write_text(str(total))
print(f"normalized={total}", flush=True)
PY"""
    second_command = r"""python - <<'PY'
import json
import os
from pathlib import Path

value = Path("normalized.json").read_text()
print(f"scenario={value}", flush=True)
PY"""
    try:
        first = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command=first_command,
                data_files=(projected,),
                yield_time_ms=30_000,
            )
        )
        second = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command=second_command,
                yield_time_ms=30_000,
            )
        )
        assert first.status == "succeeded"
        assert second.status == "succeeded"
        assert second.stdout.text.strip() == "scenario=80.5"
        assert second.data_files[0].source_id == "alipay-csv"
        assert second.receipt is not None
        assert second.receipt.data_files == second.data_files
        assert [
            item.relative_path for item in second.receipt.workspace_input_files
        ] == ["normalized.json"]
        assert second.receipt.workspace_input_files == (
            second.receipt.workspace_output_files
        )
        manifest = json.loads(
            (tmp_path / scope.workspace_id / "data" / "_manifest.json").read_text()
        )
        assert manifest["files"][0]["relative_path"] == "alipay.csv"
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_chat_session_files_are_automatic_and_follow_thread_forks(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    owner_id = "user-attachments"
    source_session_id = "thread-source"
    target_session_id = "thread-fork"
    attachment_bytes = b"merchant,amount\nCoffee,18.5\nTaxi,62\n"
    source_scope = AnalysisWorkspaceScope(
        workspace_id="workspace-chat-source",
        session_scope_id=analysis_session_scope_id(
            owner_id=owner_id,
            session_id=source_session_id,
        ),
        ledger_scope_id="ledger-chat",
    )
    target_scope = AnalysisWorkspaceScope(
        workspace_id="workspace-chat-fork",
        session_scope_id=analysis_session_scope_id(
            owner_id=owner_id,
            session_id=target_session_id,
        ),
        ledger_scope_id="ledger-chat",
    )
    command = r"""python - <<'PY'
import os
from pathlib import Path

path = Path(os.environ["VESTRY_DATA_DIR"]) / "attachments/alipay.csv"
print(path.read_text())
PY"""
    try:
        attachment, _notes = await asyncio.gather(
            service.stage_session_data_file(
                owner_id=owner_id,
                session_id=source_session_id,
                source_id="attachment:alipay",
                relative_path="attachments/alipay.csv",
                media_type="text/csv",
                handle=BytesIO(attachment_bytes),
                metadata={"kind": "chat_file", "name": "alipay.csv"},
            ),
            service.stage_session_data_file(
                owner_id=owner_id,
                session_id=source_session_id,
                source_id="attachment:notes",
                relative_path="attachments/notes.txt",
                media_type="text/plain",
                handle=BytesIO(b"private import notes"),
                metadata={"kind": "chat_file", "name": "notes.txt"},
            ),
        )
        await service.commit_staged_session_data_files(
            owner_id=owner_id,
            session_id=source_session_id,
            source_ids=frozenset({"attachment:alipay", "attachment:notes"}),
        )
        source = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=source_scope,
                command=command,
                yield_time_ms=30_000,
            )
        )
        assert source.status == "succeeded"
        assert "Coffee,18.5" in source.stdout.text
        assert {item.source_id for item in source.data_files} == {
            "attachment:alipay",
            "attachment:notes",
        }

        await service.clone_session_data_files(
            owner_id=owner_id,
            source_session_id=source_session_id,
            target_session_id=target_session_id,
            source_ids=frozenset({"attachment:alipay", "attachment:notes"}),
        )
        forked = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=target_scope,
                command=command,
                yield_time_ms=30_000,
            )
        )
        assert forked.status == "succeeded"
        assert "Taxi,62" in forked.stdout.text
        assert {item.source_id for item in forked.data_files} == {
            attachment.source_id,
            "attachment:notes",
        }

        prepared = await service.prepare_session_deletion(
            owner_id=owner_id,
            session_id=source_session_id,
        )
        assert source_scope.workspace_id in prepared
        assert source_scope.session_scope_id in prepared
        await service.commit_session_deletion(workspace_ids=prepared)
        assert not (tmp_path / source_scope.session_scope_id).exists()
    finally:
        await service.aclose()


def test_workspace_pruning_preserves_persistent_chat_session_data(tmp_path) -> None:
    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    session_scope_id = analysis_session_scope_id(
        owner_id="user-prune",
        session_id="thread-prune",
    )
    store.stage_session_data_file(
        session_scope_id,
        source_id="attachment:statement",
        relative_path="attachments/statement.csv",
        media_type="text/csv",
        handle=BytesIO(b"date,amount\n2026-09-01,18.50\n"),
        metadata={"kind": "chat_file", "name": "statement.csv"},
    )
    store.commit_staged_session_data_files(
        session_scope_id,
        source_ids=frozenset({"attachment:statement"}),
    )
    session_root = tmp_path / session_scope_id
    execution_scope = AnalysisWorkspaceScope(
        workspace_id="workspace-expired",
        session_scope_id=session_scope_id,
        ledger_scope_id="ledger-prune",
    )
    store.prepare(
        execution_scope,
        execution_id="exec-expired",
        data_files=(),
    )
    execution_root = tmp_path / execution_scope.workspace_id
    expired = time.time() - _POLICY.workspace_ttl_seconds - 60
    os.utime(session_root, (expired, expired))
    os.utime(execution_root, (expired, expired))

    assert store.prune_expired() == (execution_scope.workspace_id,)
    assert (session_root / "data" / "attachments" / "statement.csv").is_file()
    assert not execution_root.exists()


def test_session_attachment_is_invisible_until_commit_and_discardable(tmp_path) -> None:
    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    session_scope_id = analysis_session_scope_id(
        owner_id="user-stage",
        session_id="thread-stage",
    )
    binding = store.stage_session_data_file(
        session_scope_id,
        source_id="attachment:statement",
        relative_path="attachments/statement.csv",
        media_type="text/csv",
        handle=BytesIO(b"date,amount\n2026-09-01,18.50\n"),
        metadata={"kind": "chat_file", "name": "statement.csv"},
    )

    assert store.session_data_files(session_scope_id) == ()
    assert store.session_data_binding(session_scope_id, binding.source_id) == binding
    assert store.discard_staged_session_data_files(
        session_scope_id,
        source_ids=frozenset({binding.source_id}),
    ) == (binding.source_id,)
    assert store.session_data_binding(session_scope_id, binding.source_id) is None


def test_attachment_commit_recovers_after_file_publication_gap(tmp_path) -> None:
    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    session_scope_id = analysis_session_scope_id(
        owner_id="user-recovery",
        session_id="thread-recovery",
    )
    binding = store.stage_session_data_file(
        session_scope_id,
        source_id="attachment:statement",
        relative_path="attachments/statement.csv",
        media_type="text/csv",
        handle=BytesIO(b"date,amount\n2026-09-01,18.50\n"),
        metadata={"kind": "chat_file", "name": "statement.csv"},
    )
    session_root = tmp_path / session_scope_id
    staged_path = session_root / "staging" / binding.relative_path
    committed_path = session_root / "data" / binding.relative_path
    committed_path.parent.mkdir(parents=True)
    os.link(staged_path, committed_path)

    committed = store.commit_staged_session_data_files(
        session_scope_id,
        source_ids=frozenset({binding.source_id}),
    )

    assert committed == (binding.source_id,)
    assert store.session_data_binding(session_scope_id, binding.source_id) == binding
    assert not staged_path.exists()


def test_failed_fork_clone_does_not_publish_partial_target(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    source_scope_id = analysis_session_scope_id(
        owner_id="user-fork",
        session_id="source",
    )
    target_scope_id = analysis_session_scope_id(
        owner_id="user-fork",
        session_id="target",
    )
    store.stage_session_data_file(
        source_scope_id,
        source_id="attachment:statement",
        relative_path="attachments/statement.csv",
        media_type="text/csv",
        handle=BytesIO(b"date,amount\n2026-09-01,18.50\n"),
        metadata={"kind": "chat_file", "name": "statement.csv"},
    )
    store.commit_staged_session_data_files(
        source_scope_id,
        source_ids=frozenset({"attachment:statement"}),
    )

    def fail_link(*_args, **_kwargs) -> None:
        raise OSError("disk")

    monkeypatch.setattr(os, "link", fail_link)

    with pytest.raises(OSError, match="disk"):
        store.clone_session_data_files(
            source_session_scope_id=source_scope_id,
            target_session_scope_id=target_scope_id,
            source_ids=frozenset({"attachment:statement"}),
        )

    assert not (tmp_path / target_scope_id).exists()


@pytest.mark.asyncio
async def test_output_is_incremental_and_stdin_uses_host_session_id(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("incremental")
    try:
        running = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command=(
                    'python -u -c \'import time; print("one", flush=True); '
                    "time.sleep(1); print(input().upper(), flush=True)'"
                ),
                tty=True,
                yield_time_ms=250,
            )
        )
        assert running.status == "running"
        assert running.session_id > 0
        output = running.stdout.text
        completed = await service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id=scope.session_scope_id,
                session_id=running.session_id,
                chars="two\n",
                yield_time_ms=5_000,
            )
        )
        output += completed.stdout.text
        while not completed.terminal:
            completed = await service.analysis_write(
                AnalysisWriteRequest(
                    session_scope_id=scope.session_scope_id,
                    session_id=running.session_id,
                    yield_time_ms=5_000,
                )
            )
            output += completed.stdout.text
        assert completed.status == "succeeded"
        assert output.count("one") == 1
        assert output.count("TWO") == 1
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_analysis_write_terminates_a_running_process(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("terminate")
    try:
        running = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="while :; do sleep 1; done",
                yield_time_ms=250,
            )
        )
        terminated = await service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id=scope.session_scope_id,
                session_id=running.session_id,
                terminate=True,
                yield_time_ms=250,
            )
        )
        assert terminated.status == "cancelled"
        assert terminated.error_code == "analysis_cancelled"
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_workspace_runs_one_mutating_process_at_a_time(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("serial")
    try:
        running = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="while :; do sleep 1; done",
                yield_time_ms=250,
            )
        )
        with pytest.raises(ProcessError, match="analysis_write"):
            await service.analysis_exec(
                AnalysisExecRequest(
                    workspace_scope=scope,
                    command="true",
                    yield_time_ms=250,
                )
            )
        await service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id=scope.session_scope_id,
                session_id=running.session_id,
                terminate=True,
                yield_time_ms=250,
            )
        )
        completed = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="true",
                yield_time_ms=30_000,
            )
        )
        assert completed.status == "succeeded"
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_invalid_structured_output_returns_validation_diagnostic(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("invalid-result")
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command=(
                    'printf \'%s\' \'{"artifacts":[{"artifact_id":"file"}]}\' '
                    '> "$VESTRY_RESULTS_PATH"'
                ),
                yield_time_ms=30_000,
            )
        )

        assert result.status == "failed"
        assert result.error_code == "analysis_result_invalid"
        assert "artifacts.0.relative_path" in result.error_message
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_workspace_receipt_rejects_external_symlink_inputs(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("external-symlink")
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="ln -s /tmp external-scratch",
                yield_time_ms=30_000,
            )
        )

        assert result.status == "failed"
        assert result.error_code == "analysis_result_invalid"
        assert result.error_message == (
            "analysis workspace symlink target escapes its workspace"
        )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_session_deletion_removes_the_prepared_workspace_set(
    tmp_path,
    native_sandbox,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = AnalysisWorkspaceScope(
        workspace_id="workspace-delete",
        session_scope_id=analysis_session_scope_id(
            owner_id="owner-delete",
            session_id="chat-delete",
        ),
        ledger_scope_id="ledger-delete",
    )
    try:
        completed = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="true",
                yield_time_ms=30_000,
            )
        )
        assert completed.status == "succeeded"
        workspace_ids = await service.prepare_session_deletion(
            owner_id="owner-delete",
            session_id="chat-delete",
        )
        assert workspace_ids == (scope.workspace_id,)
        deleted = await service.commit_session_deletion(workspace_ids=workspace_ids)
        assert deleted == workspace_ids
        assert not (tmp_path / scope.workspace_id).exists()
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("upgrade", [False, True])
@pytest.mark.parametrize("opaque_metadata", [False, True])
async def test_published_artifact_survives_scratch_gc_and_is_deleted_with_session(
    tmp_path,
    native_sandbox,
    upgrade,
    opaque_metadata,
) -> None:
    service = AnalysisWorkspaceService(tmp_path, execution_policy=_POLICY)
    await service.initialize(native_sandbox)
    scope = _scope("published")
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="""python - <<'SCRIPT'
import json, os
from pathlib import Path
(Path(os.environ['VESTRY_OUTPUTS_DIR']) / 'report.csv').write_text('amount\\n42\\n')
Path(os.environ['VESTRY_RESULTS_PATH']).write_text(json.dumps({'artifacts': [
    {'artifact_id': 'report', 'relative_path': 'report.csv', 'mime_type': 'text/csv'}
]}))
SCRIPT""",
                yield_time_ms=30_000,
            )
        )
        assert result.status == "succeeded"
        execution_root = tmp_path / scope.workspace_id
        published_receipt = (
            tmp_path
            / scope.session_scope_id
            / "artifacts"
            / scope.workspace_id
            / result.execution_id
            / "_receipt.json"
        )
        saved_receipt = execution_root / "receipts" / f"{result.execution_id}.json"
        if opaque_metadata:
            # Artifact retrieval consumes its manifest and ownership identity,
            # not the execution producer's complete receipt contract. Additional
            # provenance fields must survive publication byte-for-byte.
            payload = json.loads(saved_receipt.read_bytes())
            payload["receipt"]["producer_annotation"] = {"retained": True}
            payload["workspace_scope"]["producer_annotation"] = "retained"
            serialized = json.dumps(payload).encode()
            saved_receipt.write_bytes(serialized)
            published_receipt.write_bytes(serialized)
        expected_receipt = saved_receipt.read_bytes()
        if upgrade:
            import shutil

            shutil.rmtree(tmp_path / scope.session_scope_id / "artifacts")
            (tmp_path / ".published-artifacts-v1").unlink()
            service.store.migrate_published_artifacts()
            service.store.migrate_published_artifacts()
        assert published_receipt.read_bytes() == expected_receipt
        expired = time.time() - _POLICY.workspace_ttl_seconds - 60
        os.utime(execution_root, (expired, expired))
        assert service.store.prune_expired() == (scope.workspace_id,)
        # Recreate the store: recovery must not depend on an in-memory result.
        store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
        catalog = store.published_artifacts(scope.session_scope_id)
        assert [item.artifact.artifact_id for item in catalog] == ["report"]
        artifact, handle = store.resolve_artifact(
            scope.workspace_id,
            result.execution_id,
            "report",
            expected_session_scope_id=scope.session_scope_id,
        )
        with handle:
            assert handle.read() == b"amount\n42\n"
        assert artifact.sha256 == result.artifacts[0].sha256
        assert published_receipt.read_bytes() == expected_receipt
        with pytest.raises(FileNotFoundError):
            store.resolve_artifact(
                scope.workspace_id,
                result.execution_id,
                "report",
                expected_session_scope_id="another-session",
            )
        store.delete_workspaces(store.workspaces_for_session(scope.session_scope_id))
        assert store.published_artifacts(scope.session_scope_id) == ()
    finally:
        await service.aclose()


def test_workspace_reuse_compares_owned_identity_not_serialized_annotations(tmp_path):
    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    scope = _scope("identity")
    store.prepare(scope, execution_id="first", data_files=())
    scope_path = tmp_path / scope.workspace_id / "scope.json"
    payload = json.loads(scope_path.read_bytes())
    payload["producer_annotation"] = "retained"
    scope_path.write_text(json.dumps(payload))
    original = scope_path.read_bytes()
    store.prepare(scope, execution_id="second", data_files=())
    assert scope_path.read_bytes() == original
    assert scope.workspace_id in store.workspaces_for_session(scope.session_scope_id)
    with pytest.raises(RuntimeError, match="scope changed"):
        store.prepare(
            scope.model_copy(update={"ledger_scope_id": "other-ledger"}),
            execution_id="third",
            data_files=(),
        )


def test_attachment_download_opens_a_file_without_base64_buffer(tmp_path, monkeypatch):
    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    store.stage_session_data_file(
        "download",
        source_id="attachment:report",
        relative_path="attachments/report.csv",
        media_type="text/csv",
        handle=BytesIO(b"amount\n42\n"),
        metadata={"name": "report.csv"},
    )
    store.commit_staged_session_data_files(
        "download", source_ids=frozenset({"attachment:report"})
    )

    def reject_buffer(*_args, **_kwargs):
        raise AssertionError("download must not construct an inline base64 file")

    monkeypatch.setattr(AnalysisDataFile, "from_bytes", reject_buffer)
    binding, handle = store.open_session_data_file("download", "attachment:report")
    with handle:
        assert handle.read(7) == b"amount\n"
        assert handle.read() == b"42\n"
    assert binding.byte_length == 10


def test_workspace_hashes_reuse_unchanged_files_and_detect_same_size_edits(
    tmp_path, monkeypatch
):
    from vestry.analysis_runtime import workspace_store

    store = AnalysisWorkspaceStore(tmp_path, policy=_POLICY)
    work = tmp_path / "work"
    work.mkdir()
    path = work / "data.csv"
    path.write_bytes(b"42")
    original = workspace_store._file_identity
    reads = []

    def count_read(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(workspace_store, "_file_identity", count_read)
    first = store.workspace_files(work)
    assert store.workspace_files(work) == first
    assert len(reads) == 1
    old = path.stat()
    path.write_bytes(b"84")
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert store.workspace_files(work)[0].sha256 != first[0].sha256
    assert len(reads) == 2
    path.unlink()
    assert store.workspace_files(work) == ()
