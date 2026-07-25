from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vestry_loop.install_old_arm_telemetry import (
    AUDIT_MODULE_SHA256,
    BASE_DURABLE_SHA256,
    BASE_REVISION,
    PATCHED_HANDLER_SHA256,
    InstallError,
    install,
)

ROOT = Path(__file__).resolve().parents[2]

_BEHAVIOR_PROBE = r'''
import asyncio
import json
from contextlib import asynccontextmanager

from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.runtime.durable_intent import DurableToolExecutionDecision


class FakeConnection:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.stages = []

    async def execute(self, sql, *args):
        if "rag_intent_tool_execution_attempts" in sql:
            if self.fail:
                raise RuntimeError("audit relation unavailable")
            self.stages.append(
                {
                    "stage": args[12],
                    "source_revision": args[13],
                    "outcome": args[14],
                }
            )
        return "INSERT 0 1"


class FakeMemory:
    def __init__(self, *, fail=False):
        self.connection = FakeConnection(fail=fail)

    @asynccontextmanager
    async def _connection(self):
        yield self.connection


class FakeStore:
    def __init__(self, action, *, audit_fail=False):
        self.action = action
        self._memory = FakeMemory(fail=audit_fail)
        self.begin_calls = []
        self.complete_calls = []

    async def begin_tool_execution(self, **kwargs):
        self.begin_calls.append(kwargs)
        return DurableToolExecutionDecision(
            action=self.action,
            output={"value": "replayed"} if self.action == "replay" else None,
        )

    async def complete_tool_execution(self, **kwargs):
        self.complete_calls.append(kwargs)
        return True


async def run_case(action, *, fail=False, audit_fail=False):
    store = FakeStore(action, audit_fail=audit_fail)
    raw_calls = []

    async def raw(arguments):
        raw_calls.append(arguments)
        if fail:
            raise ValueError("same failure")
        return {"value": 7}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"probe": raw},
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
        intent_store=store,
        intent_user_id="user-1",
        intent_session_id="session-1",
        intent_run_id="run-1",
        intent_lease_id="00000000-0000-0000-0000-000000000001",
    )
    output = await handlers["probe"](
        {"secret": "must-not-be-audited"},
        call_id="call-1",
    )
    return {
        "output": output,
        "raw_calls": raw_calls,
        "begin_calls": store.begin_calls,
        "complete_calls": store.complete_calls,
        "audit_stages": store._memory.connection.stages,
    }


async def main():
    results = {}
    for action, fail, audit_fail in (
        ("execute", False, False),
        ("execute_error", True, False),
        ("audit_outage", False, True),
        ("replay", False, False),
        ("uncertain", False, False),
    ):
        decision = action
        if action in {"execute_error", "audit_outage"}:
            decision = "execute"
        results[action] = await run_case(
            decision,
            fail=fail,
            audit_fail=audit_fail,
        )
    print(json.dumps(results, sort_keys=True))


asyncio.run(main())
'''


def _archive_into(destination: Path) -> None:
    archive = subprocess.run(
        ["git", "archive", "--format=tar", BASE_REVISION],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as bundle:
        bundle.extractall(destination, filter="data")


def _probe(source_dir: Path) -> dict[str, Any]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(source_dir)
    result = subprocess.run(
        [sys.executable, "-c", _BEHAVIOR_PROBE],
        cwd=source_dir,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _semantic_projection(result: dict[str, Any]) -> dict[str, Any]:
    return {
        case: {
            key: value
            for key, value in payload.items()
            if key != "audit_stages"
        }
        for case, payload in result.items()
    }


def test_overlay_clean_apply_compiles_and_preserves_old_runtime_behavior(
    tmp_path: Path,
) -> None:
    clean_dir = tmp_path / "clean"
    patched_dir = tmp_path / "patched"
    clean_dir.mkdir()
    patched_dir.mkdir()
    _archive_into(clean_dir)
    _archive_into(patched_dir)

    clean_behavior = _probe(clean_dir)
    result = install(patched_dir)
    patched_behavior = _probe(patched_dir)

    assert result["mode"] == "installed"
    assert result["base_revision"] == BASE_REVISION
    assert result["durable_intent_sha256"] == BASE_DURABLE_SHA256
    assert result["audit_module_sha256"] == AUDIT_MODULE_SHA256
    assert result["handler_sha256"] == PATCHED_HANDLER_SHA256
    assert _semantic_projection(patched_behavior) == _semantic_projection(
        clean_behavior
    )
    execute_stages = patched_behavior["execute"]["audit_stages"]
    assert execute_stages[:3] == [
        {
            "outcome": None,
            "source_revision": None,
            "stage": "logical_admitted",
        },
        {
            "outcome": None,
            "source_revision": None,
            "stage": "journal_claimed",
        },
        {
            "outcome": None,
            "source_revision": None,
            "stage": "physical_started",
        },
    ]
    assert execute_stages[3]["stage"] == "physical_completed"
    assert execute_stages[3]["outcome"] == "success"
    assert execute_stages[3]["source_revision"].startswith("sha256:")
    assert patched_behavior["replay"]["audit_stages"][-1]["stage"] == "replay"
    assert patched_behavior["uncertain"]["audit_stages"][-1]["stage"] == (
        "uncertain"
    )
    assert patched_behavior["audit_outage"]["audit_stages"] == []


def test_overlay_refuses_any_durable_journal_drift(tmp_path: Path) -> None:
    _archive_into(tmp_path)
    durable = tmp_path / "vestry/runtime/durable_intent.py"
    durable.write_text(durable.read_text() + "\n# drift\n")

    with pytest.raises(InstallError, match=r"durable_intent\.py"):
        install(tmp_path)


def test_overlay_source_is_append_only_and_does_not_touch_canonical_journal() -> None:
    source = (Path(__file__).with_name("old_arm_tool_audit.py")).read_text()

    assert "INSERT INTO rag_intent_tool_execution_attempts" in source
    assert "rag_intent_tool_executions" not in source
    assert "UPDATE rag_intent" not in source
    assert "DELETE FROM rag_intent" not in source
    assert "arguments_hash" in source
    assert "payload JSON" not in source
    assert "output JSON" not in source
