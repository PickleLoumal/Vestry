"""Real subprocess checks for the memory worker's command lifetime."""

from __future__ import annotations

import asyncio
import shlex
import sys
from pathlib import Path

import pytest

from vestry.memories.worker import ConsolidationCommands
from vestry.runtime.providers.model_info import ProviderModelInfo


@pytest.mark.asyncio
async def test_managed_commands_cannot_modify_sources_or_controls(tmp_path):
    """A rejected source edit must not poison the later publication check."""
    import platform

    if platform.system() != "Darwin":
        pytest.skip("Requires the native macOS sandbox")
    sources = tmp_path / "sessions"
    sources.mkdir()
    evidence = sources / "thread.jsonl"
    evidence.write_text("Original source\n")
    controls = tmp_path / ".knowledge-control.json"
    controls.write_text('{"learn_from_conversations":true}\n')
    commands = ConsolidationCommands(tmp_path, parent_policy="managed")
    try:
        for target in (evidence, controls):
            result = await commands.exec(
                {
                    "cmd": f"printf 'rewritten' > {shlex.quote(str(target))}",
                    "login": False,
                }
            )
            assert result["exit_code"] != 0
        assert evidence.read_text() == "Original source\n"
        assert controls.read_text() == '{"learn_from_conversations":true}\n'
        result = await commands.exec(
            {
                "cmd": "mkdir -p knowledge/topics; "
                "printf 'Reviewed topic' > knowledge/topics/current.md",
                "login": False,
            }
        )
        assert result["exit_code"] == 0
        assert (
            tmp_path / "knowledge/topics/current.md"
        ).read_text() == "Reviewed topic"
    finally:
        await commands.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("workdir", [None, ".", "knowledge", "~", "~/nested"])
async def test_managed_workdir_uses_memory_root_and_sandbox_home(
    tmp_path, monkeypatch, workdir
):
    import platform

    if platform.system() != "Darwin":
        pytest.skip("Requires the native macOS sandbox")
    backend = tmp_path / "backend"
    backend.mkdir()
    root = tmp_path / "memory"
    root.mkdir()
    home = root / ".git/memory-command-runtime/home"
    (home / "nested").mkdir(parents=True)
    monkeypatch.chdir(backend)
    commands = ConsolidationCommands(root, parent_policy="managed")
    expected = (
        home / "nested"
        if workdir == "~/nested"
        else home
        if workdir == "~"
        else root / "knowledge"
        if workdir == "knowledge"
        else root
    )
    try:
        result = await commands.exec(
            {"cmd": "pwd -P", "workdir": workdir, "login": False}
        )
        assert result["exit_code"] == 0
        assert result["output"].strip() == str(expected.resolve())
    finally:
        await commands.close()


@pytest.mark.asyncio
async def test_model_activity_is_visible_before_consolidation_finishes(
    tmp_path, monkeypatch
):
    from vestry.memories import worker
    from vestry.memories.wiki import WikiOrganization
    from vestry.orchestrator.tool_outcome import (
        ToolHandlerExecutionState,
        ToolOutcome,
        ToolOutcomeKind,
        ToolResponseAction,
        ToolSideEffectState,
    )
    from vestry.runtime.loop.model_loop import (
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeContextWindowUsage,
        RuntimeReasoningWindowStarted,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    organization = WikiOrganization(
        id="activity-test",
        stage="organizing",
        progress=25,
        commentary="已识别礼物相关偏好。",
    )
    outcome = ToolOutcome(
        tool_name="exec_command",
        kind=ToolOutcomeKind.SUCCEEDED,
        execution_state=ToolHandlerExecutionState.COMPLETED,
        side_effect_state=ToolSideEffectState.POSSIBLE,
        response_action=ToolResponseAction.CONTINUE,
        summary="Command returned",
        _output_json='{"exit_code":1}',
    )

    class Loop:
        def __init__(self, **_kwargs):
            pass

        async def run(self, **kwargs):
            assert kwargs["instructions"] == "Organize"
            assert kwargs["input"] == [
                {
                    "type": "message",
                    "role": "user",
                    "content": "Organize the changed conversation sources.",
                }
            ]
            yield RuntimeAssistantMessageStart("progress-a", "commentary", 0)
            assert organization.commentary == "已识别礼物相关偏好。"
            yield RuntimeAssistantMessageDelta(
                "progress-a", "commentary", "正在合并", 0
            )
            assert organization.commentary == "正在合并"
            yield RuntimeAssistantMessageDelta(
                "progress-a", "commentary", "重复的礼物偏好。", 0
            )
            assert organization.commentary == "正在合并重复的礼物偏好。"
            yield RuntimeAssistantMessage(
                "progress-a", "commentary", "正在合并重复的礼物偏好。"
            )
            assert organization.commentary == "正在合并重复的礼物偏好。"
            yield RuntimeReasoningWindowStarted("window", 0, "medium", "medium")
            assert organization.detail == "Generating and updating topics"
            assert organization.commentary == "正在合并重复的礼物偏好。"
            yield RuntimeContextWindowUsage(
                active_context_tokens=800, provider_model="test"
            )
            assert organization.model_responses == 1
            yield RuntimeToolStart(
                "call", "exec_command", False, {"cmd": "private source content"}
            )
            assert organization.detail == "Reading and updating memory files"
            assert "private source content" not in organization.model_dump_json()
            yield RuntimeToolEnd(
                "call",
                "exec_command",
                False,
                "Command returned",
                {"exit_code": 1},
                outcome,
                10,
            )
            assert organization.tool_calls == 1
            assert organization.updated_at is not None
            assert organization.progress == 25
            yield RuntimeAssistantMessageStart("progress-b", "commentary", 0)
            assert organization.commentary == "正在合并重复的礼物偏好。"
            yield RuntimeAssistantMessage(
                "progress-b", "commentary", "", status="retracted"
            )
            assert organization.commentary == "正在合并重复的礼物偏好。"
            yield RuntimeAssistantMessageDelta(
                "progress-b", "commentary", "正在核对人物关系来源。", 0
            )
            yield RuntimeAssistantMessage(
                "progress-a", "commentary", "", status="retracted"
            )
            assert organization.commentary == "正在核对人物关系来源。"
            yield RuntimeAssistantMessage(
                "answer", "final_answer", "Do not show the final answer as progress."
            )
            assert organization.commentary == "正在核对人物关系来源。"
            yield RuntimeAssistantMessage(
                "progress-b", "commentary", "", status="retracted"
            )
            assert organization.commentary is None
            yield RuntimeCompleted("response", {})

    monkeypatch.setattr(worker, "ModelToolLoop", Loop)
    await worker.consolidate(
        root=tmp_path,
        client=None,
        model="test",
        prompt="Organize",
        parent_policy="disabled",
        organization=organization,
        model_info=ProviderModelInfo(
            context_window=10_000,
            auto_compact_token_limit_override=8000,
            effective_context_window_percent=100,
            source_url="https://test.invalid/model",
        ),
    )
    assert organization.stage == "organizing"


def _background_command(*, keep_leader: bool, inherit_output: bool) -> str:
    child = "\n".join(
        (
            "import signal, time",
            "from pathlib import Path",
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)",
            "Path('child-ready').touch()",
            "while not Path('release-child').exists():",
            "    time.sleep(0.01)",
            "Path('late-write').write_text('must not be published')",
        )
    )
    redirect = "" if inherit_output else " >/dev/null 2>&1"
    return (
        f"{shlex.quote(sys.executable)} -c {shlex.quote(child)}{redirect} &\n"
        "child=$!\n"
        "while [ ! -e child-ready ]; do sleep 0.01; done\n"
        + ('wait "$child"' if keep_leader else "exit 0")
    )


async def _wait_for_file(path: Path) -> None:
    async with asyncio.timeout(5):
        while not path.exists():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
@pytest.mark.parametrize("inherit_output", [False, True])
async def test_leader_completion_stops_background_writes(tmp_path, tty, inherit_output):
    commands = ConsolidationCommands(tmp_path, parent_policy="disabled")
    # Yield immediately so the test can keep the process identity after the
    # completed command has been removed from the worker's session registry.
    result = await commands.exec(
        {
            "cmd": _background_command(
                keep_leader=False, inherit_output=inherit_output
            ),
            "shell": "/bin/sh",
            "login": False,
            "tty": tty,
            "yield_time_ms": 0,
        }
    )
    session = commands.sessions[result["session_id"]]
    try:
        result = await commands.stdin(
            {"session_id": session.session_id, "yield_time_ms": 5000}
        )
        assert result.get("exit_code") == 0, result
        assert "session_id" not in result
        assert (tmp_path / "child-ready").exists()
        (tmp_path / "release-child").touch()
        await asyncio.sleep(0.15)
        assert not (tmp_path / "late-write").exists()
        assert not session.process_group.members()
        assert all(reader.done() for reader in session.readers)
        assert not commands.sessions
    finally:
        # Also reap the background process when checking the unfixed worker.
        await session.terminate(0.1)
        await commands.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
async def test_cancelled_owner_stops_running_command_and_background_writes(
    tmp_path, tty
):
    commands = ConsolidationCommands(tmp_path, parent_policy="disabled")

    async def run_owner():
        # This is the same ownership boundary as consolidate(): even when its
        # awaited execution is cancelled, the worker must close its commands.
        try:
            await commands.exec(
                {
                    "cmd": _background_command(keep_leader=True, inherit_output=False),
                    "shell": "/bin/sh",
                    "login": False,
                    "tty": tty,
                    "yield_time_ms": 30000,
                }
            )
        finally:
            await commands.close()

    owner = asyncio.create_task(run_owner())
    try:
        await _wait_for_file(tmp_path / "child-ready")
        (session,) = commands.sessions.values()
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(owner, 5)
        (tmp_path / "release-child").touch()
        await asyncio.sleep(0.15)
        assert not (tmp_path / "late-write").exists()
        assert session.process.poll() is not None
        assert not session.process_group.members()
        assert all(reader.done() for reader in session.readers)
        assert not commands.sessions
        assert not commands.monitors
    finally:
        if not owner.done():
            owner.cancel()
        await asyncio.gather(owner, return_exceptions=True)
        await commands.close()
