from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from vestry.analysis_runtime import (
    AnalysisArtifact,
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisWorkspaceScope,
    analysis_data_manifest_sha256,
    analysis_published_output_sha256,
    analysis_runtime_fingerprint,
    analysis_workspace_manifest_sha256,
)
from vestry.analysis_runtime.contracts import (
    analysis_request_hash,
)


def _scope() -> AnalysisWorkspaceScope:
    return AnalysisWorkspaceScope(
        workspace_id="workspace-contract",
        session_scope_id="session-contract",
        ledger_scope_id="ledger-contract",
    )


def test_request_hash_covers_unified_exec_and_projected_data() -> None:
    data = AnalysisDataFile.from_bytes(
        source_id="ledger-csv",
        relative_path="ledger.csv",
        media_type="text/csv",
        content=b"amount\n42\n",
    )
    request = AnalysisExecRequest(
        workspace_scope=_scope(),
        command="node -e 'console.log(42)'",
        shell="/bin/zsh",
        tty=True,
        data_files=(data,),
    )
    original = analysis_request_hash(request)
    for field, replacement in (
        ("command", "ruby -e 'puts 42'"),
        ("shell", "/bin/sh"),
        ("tty", False),
        ("login", True),
        ("data_files", (data.model_copy(update={"source_id": "other"}),)),
    ):
        assert (
            analysis_request_hash(request.model_copy(update={field: replacement}))
            != original
        )


@pytest.mark.parametrize("workdir", ("/tmp", "../outside", "nested/../../outside"))
def test_workdir_must_be_relative_to_the_workspace(workdir: str) -> None:
    with pytest.raises(ValidationError, match="workdir"):
        AnalysisExecRequest(
            workspace_scope=_scope(),
            command="true",
            workdir=workdir,
        )


def test_receipt_deserialization_does_not_rehash_owned_manifests(monkeypatch) -> None:
    scope = _scope()
    binding = AnalysisDataBinding.from_data_file(
        AnalysisDataFile.from_bytes(
            source_id="ledger-csv",
            relative_path="ledger.csv",
            media_type="text/csv",
            content=b"amount\n42\n",
        )
    )
    command = "python model.py"
    now = datetime.now(UTC)
    receipt = AnalysisExecutionReceipt.create(
        execution_id="exec-1",
        workspace_scope=scope,
        command=command,
        request_sha256="1" * 64,
        shell="/bin/sh",
        workdir=".",
        data_files=(binding,),
        data_manifest_sha256=analysis_data_manifest_sha256((binding,)),
        workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(()),
        workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(()),
        published_output_sha256="2" * 64,
        runner_version="analysis-unified-exec-v1",
        runtime_fingerprint="3" * 64,
        sandbox_policy_sha256="4" * 64,
        dependency_fingerprint="5" * 64,
        started_at=now,
        finished_at=now,
        duration_ms=0,
        exit_code=0,
    )
    assert receipt.receipt_sha256 != "0" * 64

    def no_rehash(*_args, **_kwargs):
        pytest.fail("Deserialization recalculated an archive digest")

    monkeypatch.setattr("vestry.analysis_runtime.contracts.sha256_hex", no_rehash)
    restored = AnalysisExecutionReceipt.model_validate_json(receipt.model_dump_json())
    assert restored == receipt


def test_result_deserialization_preserves_artifacts_without_rehashing(
    monkeypatch,
) -> None:
    now = datetime.now(UTC)
    scope = _scope()
    request = AnalysisExecRequest(workspace_scope=scope, command="true")
    artifact = AnalysisArtifact(
        artifact_id="scenario",
        relative_path="scenario.csv",
        mime_type="text/csv",
        sha256="1" * 64,
        byte_length=10,
    )
    receipt = AnalysisExecutionReceipt.create(
        execution_id="execution-artifact-binding",
        workspace_scope=scope,
        command=request.command,
        request_sha256=analysis_request_hash(request),
        shell="/bin/sh",
        workdir=".",
        tty=False,
        login=False,
        data_manifest_sha256=analysis_data_manifest_sha256(()),
        workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(()),
        workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(()),
        published_output_sha256=analysis_published_output_sha256(
            artifacts=(artifact,),
        ),
        runner_version="analysis-unified-exec-v1",
        runtime_fingerprint=analysis_runtime_fingerprint(
            shell="/bin/sh",
            runner_version="analysis-unified-exec-v1",
        ),
        sandbox_policy_sha256="2" * 64,
        dependency_fingerprint="3" * 64,
        started_at=now,
        finished_at=now,
        duration_ms=0,
        exit_code=0,
    )

    result = AnalysisExecutionResult(
        workspace_id=scope.workspace_id,
        workspace_scope=scope,
        session_id=123,
        execution_id=receipt.execution_id,
        status="succeeded",
        command=request.command,
        request_sha256=receipt.request_sha256,
        shell=receipt.shell,
        workdir=receipt.workdir,
        data_manifest_sha256=receipt.data_manifest_sha256,
        artifacts=(artifact,),
        receipt=receipt,
        started_at=now,
        finished_at=now,
        duration_ms=0,
        exit_code=0,
    )

    def no_rehash(*_args, **_kwargs):
        pytest.fail("Result deserialization recalculated an archive digest")

    monkeypatch.setattr("vestry.analysis_runtime.contracts.sha256_hex", no_rehash)
    restored = AnalysisExecutionResult.model_validate_json(result.model_dump_json())
    assert restored.artifacts == (artifact,)
    assert restored.receipt == receipt


def test_long_nested_paths_survive_analysis_and_chat_wire_round_trips() -> None:
    from vestry.presentation.schemas.ws import ChatAttachmentReferenceModel

    path = "segment/" * 80 + "data.json"
    data = AnalysisDataFile.from_json(
        source_id="long-path", relative_path=path, data={"amount": "42"}
    )
    binding = AnalysisDataBinding.from_data_file(data)
    assert binding.relative_path == path
    request = AnalysisExecRequest(
        workspace_scope=AnalysisWorkspaceScope(
            workspace_id="workspace",
            session_scope_id="session",
            ledger_scope_id="ledger",
        ),
        command="pwd",
        workdir="segment/" * 80,
        data_files=(data,),
    )
    assert AnalysisExecRequest.model_validate_json(request.model_dump_json()) == request
    attachment = ChatAttachmentReferenceModel.model_validate(
        {
            "id": "long-path",
            "name": "data.json",
            "mediaType": data.media_type,
            "sourceId": data.source_id,
            "relativePath": path,
            "sha256": data.sha256,
            "byteLength": data.byte_length,
            "contentHref": "/artifacts/long-path",
        }
    )
    assert attachment.model_dump(by_alias=True)["relativePath"] == path
