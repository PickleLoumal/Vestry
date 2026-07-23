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

from benchmarks.vestry_loop import old_arm_accounting as accounting
from benchmarks.vestry_loop.install_old_arm_accounting import (
    BASE_FILE_SHA256,
    BASE_REVISION,
    OBSERVER_MODULE_SHA256,
    PATCHED_AGENTS_SHA256,
    PATCHED_CHAT_SHA256,
    PATCHED_TURN_CONTEXT_SHA256,
    InstallError,
    install,
    restore,
)

ROOT = Path(__file__).resolve().parents[2]

_BEHAVIOR_PROBE = r'''
import asyncio
import inspect
import json
from types import SimpleNamespace

from vestry.attribution.run import AttributionRun
from vestry.orchestrator.langgraph.turn_opening import classify_opening_route
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.turn_context import RuntimeTurnContext


class CaptureClient:
    enabled = True

    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return {"output_text": '{"opening_route":"direct"}'}


class FakeMemory:
    def __init__(self):
        self.title_completions = []

    async def prepare_session_title_generation(self, session_id, *, user_id):
        return True

    async def complete_session_title_generation(self, session_id, **kwargs):
        self.title_completions.append({"session_id": session_id, **kwargs})

    async def fail_session_title_generation(self, *args, **kwargs):
        raise AssertionError("title generation unexpectedly failed")


class FakeTitleService:
    def __init__(self):
        self.calls = []

    async def generate_title(self, **kwargs):
        self.calls.append(kwargs)
        await asyncio.sleep(0)
        return SimpleNamespace(
            title="Stable title",
            status="generated",
            source="provider",
            error=None,
        )


class FakeExtractor:
    def __init__(self):
        self.calls = []

    async def run(self, **kwargs):
        self.calls.append(kwargs)
        await asyncio.sleep(0)
        return SimpleNamespace(
            status="no_op",
            reason=None,
            ops_applied=0,
            ops_proposed=0,
        )


async def main():
    client = CaptureClient()
    context = RuntimeTurnContext(
        run_id="run-probe",
        query="hello",
        provider="glm",
        provider_model="glm-probe",
        session_id="session-probe",
        actor="user-probe",
        user_id="user-probe",
    )
    with context.install_runtime_scopes(memory_service=None):
        route = await classify_opening_route(
            "hello",
            client=client,
            model="glm-probe",
        )

    memory = FakeMemory()
    title = FakeTitleService()
    extractor = FakeExtractor()
    background = set()
    service = LangGraphChatService(
        runtime_service=object(),
        memory_service=memory,
        memory_extractor=extractor,
        session_title_service=title,
        background_tasks=background,
    )
    observer = getattr(service, "_accounting_observer", None)
    if observer is not None:
        observer.ensure_run(
            user_id="user-probe",
            session_id="session-probe",
            run_id="run-probe",
        )

    title_kwargs = {
        "session_id": "session-probe",
        "user_id": "user-probe",
        "first_user_query": "hello",
        "assistant_response_excerpt": "",
    }
    if "run_id" in inspect.signature(
        service._maybe_schedule_session_title_generation
    ).parameters:
        title_kwargs["run_id"] = "run-probe"
    await service._maybe_schedule_session_title_generation(**title_kwargs)
    await asyncio.gather(*tuple(background))

    memory_kwargs = {
        "user_id": "user-probe",
        "session_id": "session-probe",
        "query": "hello",
        "events": (),
    }
    if "run_id" in inspect.signature(
        service._maybe_schedule_memory_extraction
    ).parameters:
        memory_kwargs["run_id"] = "run-probe"
    service._maybe_schedule_memory_extraction(**memory_kwargs)
    await asyncio.gather(*tuple(background))

    raw_calls = []

    async def raw_tool(arguments):
        raw_calls.append(arguments)
        return {"ok": True, "value": arguments["value"]}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"probe": raw_tool},
        attribution_run=AttributionRun.open(
            run_id="run-probe",
            session_id="session-probe",
        ),
    )
    tool_output = await handlers["probe"]({"value": 7}, call_id="call-probe")

    request = context.to_graph_request()
    request_projection = {
        "run_id": request.run_id,
        "query": request.query,
        "provider": request.provider.value,
        "provider_model": request.provider_model,
        "thread_id": request.thread_id,
        "assistant_id": request.assistant_id,
        "graph_name": request.graph_name,
        "metadata": dict(request.metadata),
    }
    print(json.dumps({
        "context_request": request_projection,
        "extractor_calls": extractor.calls,
        "opening_route": route,
        "provider_calls": client.calls,
        "title_calls": title.calls,
        "title_completions": memory.title_completions,
        "tool_calls": raw_calls,
        "tool_output": tool_output,
    }, sort_keys=True))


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
    return json.loads(result.stdout.splitlines()[-1])


def test_install_is_exact_reversible_and_semantically_neutral(
    tmp_path: Path,
) -> None:
    clean = tmp_path / "clean"
    patched = tmp_path / "patched"
    restore_source = tmp_path / "restore-source"
    clean.mkdir()
    patched.mkdir()
    restore_source.mkdir()
    _archive_into(clean)
    _archive_into(patched)
    _archive_into(restore_source)

    clean_behavior = _probe(clean)
    receipt = install(
        patched,
        source_revision=BASE_REVISION,
        calibration_iterations=200,
    )
    patched_behavior = _probe(patched)

    assert patched_behavior == clean_behavior
    assert receipt["contract_sha256"] == (
        "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
    )
    assert receipt["calibration_receipt"]["iterations"] == 200
    assert receipt["calibration_receipt"]["overhead_p95_us"] >= 0
    assert receipt["patched_file_sha256"] == {
        "vestry/presentation/routers/agents.py": PATCHED_AGENTS_SHA256,
        "vestry/runtime/chat_service.py": PATCHED_CHAT_SHA256,
        "vestry/runtime/old_arm_accounting.py": OBSERVER_MODULE_SHA256,
        "vestry/runtime/turn_context.py": PATCHED_TURN_CONTEXT_SHA256,
    }
    assert receipt["tool_handler_sha256"] == BASE_FILE_SHA256[
        "vestry/orchestrator/tool_runtime_handlers.py"
    ]

    restored = restore(
        patched,
        clean_source_dir=restore_source,
        source_revision=BASE_REVISION,
    )
    assert restored["mode"] == "restored"
    assert not (patched / "vestry/runtime/old_arm_accounting.py").exists()
    assert _probe(patched) == clean_behavior
    for relative, expected in BASE_FILE_SHA256.items():
        assert (
            __import__("hashlib").sha256((patched / relative).read_bytes()).hexdigest()
            == expected
        )


def test_install_rejects_semantic_or_tool_source_drift(tmp_path: Path) -> None:
    _archive_into(tmp_path)
    handler = tmp_path / "vestry/orchestrator/tool_runtime_handlers.py"
    handler.write_text(handler.read_text() + "\n# drift\n")

    with pytest.raises(InstallError, match="tool_runtime_handlers"):
        install(
            tmp_path,
            source_revision=BASE_REVISION,
            calibration_iterations=100,
        )


class _FakeStore:
    def __init__(self, *, fail_open: bool = False) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self.fail_open = fail_open

    async def open_after_terminal(self, **kwargs: Any) -> None:
        self.calls.append(("open", kwargs["terminal_event"]))
        if self.fail_open:
            raise RuntimeError("observer unavailable")

    async def register_job(self, **kwargs: Any) -> None:
        self.calls.append(("register", kwargs["job"].job_kind))

    async def seal(self, **_kwargs: Any) -> None:
        self.calls.append(("seal", None))

    async def mark_job_running(self, **kwargs: Any) -> None:
        self.calls.append(("running", kwargs["job"].job_kind))

    async def complete_job(self, **kwargs: Any) -> None:
        self.calls.append(("completed", kwargs["job"].job_kind))

    async def fail_job(self, **kwargs: Any) -> None:
        self.calls.append(("failed", kwargs["job"].job_kind))

    async def cancel_job(self, **kwargs: Any) -> None:
        self.calls.append(("cancelled", kwargs["job"].job_kind))


@pytest.mark.asyncio
async def test_registration_and_seal_happen_only_after_client_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _FakeStore()
    monkeypatch.setattr(
        accounting,
        "RunAccountingBarrierStore",
        lambda **_: store,
    )
    observer = accounting.OldArmAccountingObserver(memory_service=object())
    observer.ensure_run(user_id="user-1", session_id="session-1", run_id="run-1")
    job = observer.declare_job(run_id="run-1", job_kind="session_title")
    await job.mark_running()
    await job.mark_completed()
    assert store.calls == []

    await observer.after_client_terminal(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        events=[type("Event", (), {"event": "tool_result"})()],
    )
    assert store.calls == []

    await observer.after_client_terminal(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        events=[type("Event", (), {"event": "run_completed"})()],
    )
    assert store.calls == [
        ("open", "run_completed"),
        ("register", "session_title"),
        ("seal", None),
        ("running", "session_title"),
        ("completed", "session_title"),
    ]


@pytest.mark.asyncio
async def test_observer_failure_is_fail_open_for_old_user_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _FakeStore(fail_open=True)
    monkeypatch.setattr(
        accounting,
        "RunAccountingBarrierStore",
        lambda **_: store,
    )
    observer = accounting.OldArmAccountingObserver(memory_service=object())
    observer.ensure_run(user_id="user-1", session_id="session-1", run_id="run-1")

    await observer.after_client_terminal(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        events=[type("Event", (), {"event": "run_completed"})()],
    )

    assert store.calls == [("open", "run_completed")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("usage_durable", "terminal_call"),
    ((True, "completed"), (False, "failed")),
)
async def test_background_job_fails_closed_on_missing_glm_usage(
    monkeypatch: pytest.MonkeyPatch,
    usage_durable: bool,
    terminal_call: str,
) -> None:
    store = _FakeStore()
    ledger = accounting.LocalJobLedger(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
    )
    job = ledger.declare(job_kind="session_title")

    async def _usage_check(*, scenario: str) -> bool:
        assert scenario == "session_title"
        return usage_durable

    monkeypatch.setattr(job, "_glm_usage_is_durable", _usage_check)
    await job.mark_running()
    await job.mark_completed_after_glm_usage(scenario="session_title")
    assert store.calls == []
    await job.activate(store=store, user_id="user-1")  # type: ignore[arg-type]

    assert store.calls == [
        ("running", "session_title"),
        (terminal_call, "session_title"),
    ]


def test_contract_is_provider_neutral_payload_free_and_glm_usage_gated() -> None:
    source = Path(accounting.__file__).read_text()

    assert accounting.ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT == (
        "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
    )
    assert "provider = 'glm'" in source
    assert "input_tokens > 0" in source
    assert "output_tokens > 0" in source
    assert "cost_source" not in source
    assert "cost_usd_ticks" not in source
    assert "prompt JSON" not in source
    assert "output JSON" not in source
