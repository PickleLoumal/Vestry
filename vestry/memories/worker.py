"""Recoverable consolidation on the existing model loop and process executor.

No chat session persistence, memory recursion, MCP, apps or ledger tools.
Approval is Never, as in Codex phase2::agent_config; managed commands can write
knowledge pages and private scratch state. Parent policies are inherited.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from vestry.analysis_runtime.sandbox import (
    SandboxCommand,
    SandboxLayout,
    resolve_native_analysis_sandbox,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import ToolPolicyEngine
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime.command_process import ProcessSession
from vestry.runtime.durable_intent import IntentFrontierCompaction
from vestry.runtime.loop.compaction import (
    SUMMARIZATION_PROMPT,
    AutoCompactTokenLimitScope,
    ContextCompactor,
    estimate_provider_input_budget,
    observed_frontier_requires_compaction,
    policy_from_model_info,
    project_frontier_history,
)
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeAssistantMessage,
    RuntimeAssistantMessageDelta,
    RuntimeAssistantMessageStart,
    RuntimeCompleted,
    RuntimeContextWindowUsage,
    RuntimeReasoningWindowStarted,
    RuntimeStreamError,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolStart,
)
from vestry.runtime.transcript_items import (
    provider_input_from_response_items,
    validate_response_item,
)

from .wiki import WikiOrganization


class ExecArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cmd: str
    workdir: str | None = None
    shell: str | None = None
    login: bool = True
    tty: bool = False
    yield_time_ms: int = 10000
    max_output_tokens: int = 10000


class StdinArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: int
    chars: str = ""
    yield_time_ms: int = 1000
    max_output_tokens: int = 10000


class ConsolidationCommands:
    def __init__(
        self, root: Path, *, parent_policy: Literal["managed", "disabled", "external"]
    ) -> None:
        self.root = root.resolve()
        self.parent_policy = parent_policy
        self.sandbox = (
            resolve_native_analysis_sandbox() if parent_policy == "managed" else None
        )
        self.sessions: dict[int, ProcessSession] = {}
        self.monitors: set[asyncio.Task] = set()

    async def exec(self, arguments: dict, *, call_id: str | None = None) -> dict:
        del call_id  # Shared invocation protocol; processes have their own IDs.
        args = ExecArguments.model_validate(arguments)
        layout = None
        if self.sandbox:
            # Source records and application-owned controls remain read-only.
            # Scratch state stays outside the inspected/published memory tree.
            knowledge = self.root / "knowledge"
            scratch = self.root / ".git" / "memory-command-runtime"
            home, temporary = scratch / "home", scratch / "tmp"
            for directory in (knowledge, home, temporary):
                directory.mkdir(parents=True, exist_ok=True)
            layout = SandboxLayout(
                work_dir=knowledge,
                data_dir=self.root,
                outputs_dir=knowledge,
                home_dir=home,
                tmp_dir=temporary,
                results_path=knowledge / "results.json",
            )
        workdir = args.workdir or "."
        child_home = layout.home_dir if layout else Path.home()
        if workdir == "~" or workdir.startswith("~/"):
            directory = child_home / workdir[2:] if workdir != "~" else child_home
        else:
            directory = Path(workdir)
            if not directory.is_absolute():
                directory = self.root / directory
        directory = directory.resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("Memory command workdir must be a directory")
        command = SandboxCommand(
            shell=Path(args.shell or os.environ.get("SHELL", "/bin/sh")),
            command=args.cmd,
            login=args.login,
            workdir=directory,
        )
        if self.sandbox:
            launch = self.sandbox.builder(layout, command)
            argv, environment = launch.argv, dict(launch.env)
        else:
            argv = (
                str(command.shell),
                "-lc" if command.login else "-c",
                command.command,
            )
            environment = dict(os.environ)
        session_id = secrets.randbelow(2**31 - 1) + 1
        while session_id in self.sessions:
            session_id = secrets.randbelow(2**31 - 1) + 1
        session = ProcessSession.spawn(
            argv=argv,
            cwd=command.workdir,
            environment=environment,
            tty=args.tty,
            session_id=session_id,
            max_output_bytes=1024 * 1024,
        )
        self.sessions[session_id] = session
        monitor = asyncio.create_task(
            self._monitor(session), name=f"memory-command-{session_id}"
        )
        self.monitors.add(monitor)
        monitor.add_done_callback(self.monitors.discard)
        return await self._collect(session, args.yield_time_ms, args.max_output_tokens)

    async def stdin(self, arguments: dict, *, call_id: str | None = None) -> dict:
        del call_id
        args = StdinArguments.model_validate(arguments)
        session = self.sessions[args.session_id]
        async with session.interaction_lock:
            if args.chars:
                await session.write_stdin(args.chars.encode())
            return await self._collect(
                session, args.yield_time_ms, args.max_output_tokens
            )

    async def _monitor(self, session: ProcessSession) -> None:
        try:
            await asyncio.to_thread(session.process.wait)
        finally:
            try:
                # The shell can exit while its background jobs still write.
                # Reap the owned group before publishing command completion.
                await session.terminate(2.0)
            finally:
                try:
                    await session.finish_output(2.0)
                finally:
                    session.close_streams()
                    session.done.set()

    async def _collect(
        self, session: ProcessSession, wait_ms: int, tokens: int
    ) -> dict:
        started = time.monotonic()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                session.done.wait(), max(0, min(wait_ms, 30000)) / 1000
            )
        stdout = session.stdout.drain(max(0, tokens))
        stderr = session.stderr.drain(max(0, tokens - len(stdout.text.encode()) // 4))
        result = {
            "output": stdout.text + stderr.text,
            "wall_time_seconds": time.monotonic() - started,
        }
        if session.done.is_set():
            result["exit_code"] = session.process.returncode
            self.sessions.pop(session.session_id, None)
        else:
            result["session_id"] = session.session_id
        return result

    def tools(self) -> tuple[ToolDef, ...]:
        return tuple(
            ToolDef(
                name=name,
                input_schema=schema.model_json_schema(),
                handler=handler,
                description_builder=description,
                display=ToolDisplaySpec(
                    user_facing_name=name, capability_kind="command"
                ),
                runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.WORKSPACE_WRITE),
                semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
                catalog=ToolCatalogSpec(
                    namespace="functions",
                    permission_class="read",
                    resource_claims=(ResourceClaim("memory", str(self.root), "write"),),
                ),
            )
            for name, schema, handler, description in (
                (
                    "exec_command",
                    ExecArguments,
                    self.exec,
                    "Run a shell command in the memory workspace. Returns output "
                    "or a session_id for continued interaction. Use commands to "
                    "read, search, create and edit memory files.",
                ),
                (
                    "write_stdin",
                    StdinArguments,
                    self.stdin,
                    "Write characters to an existing command session, or poll its "
                    "output with empty chars.",
                ),
            )
        )

    async def close(self) -> None:
        await asyncio.gather(
            *(
                session.terminate(2.0)
                for session in self.sessions.values()
                if not session.done.is_set()
            )
        )
        await asyncio.gather(*self.monitors, return_exceptions=True)
        self.sessions.clear()


async def consolidate(
    *,
    root: Path,
    client,
    model: str,
    prompt: str,
    parent_policy: Literal["managed", "disabled", "external"],
    model_info,
    max_output_tokens: int | None = None,
    organization: WikiOrganization | None = None,
    resume: dict | None = None,
    checkpoint=None,
) -> None:
    commands = ConsolidationCommands(root, parent_policy=parent_policy)
    loop = ModelToolLoop(
        client=client,
        tool_registry=compile_tool_execution_snapshot(
            ToolRegistry(tool_defs=commands.tools())
        ),
        tool_policy_engine=ToolPolicyEngine(),
    )
    completed = False
    commentary_item: str | None = None
    commentary_text = ""
    displayed_commentary_item: str | None = None

    async def summarize(messages):
        if organization:
            organization.detail = "Condensing working context"
            organization.updated_at = time.time()
        summary = ""
        async for event in ModelToolLoop(client=client).run(
            model=model,
            instructions=prompt,
            input=[*messages, {"role": "user", "content": SUMMARIZATION_PROMPT}],
            reasoning={"effort": "low"},
            max_output_tokens=max_output_tokens,
            metadata={"purpose": "memory_consolidation_compaction"},
        ):
            if organization:
                organization.updated_at = time.time()
                if isinstance(event, RuntimeContextWindowUsage):
                    organization.model_responses += 1
            if isinstance(event, RuntimeStreamError) and organization:
                organization.detail = "Connection interrupted; retrying"
            if isinstance(event, RuntimeTextDelta):
                summary = event.text
        return summary

    policy = policy_from_model_info(
        model_info, enabled=True, reserved_output_tokens=max_output_tokens or 0
    )
    compactor = ContextCompactor(policy=policy, summarizer=summarize)
    instructions = {"role": "system", "content": prompt}

    async def compact(state):
        compaction_required = observed_frontier_requires_compaction(state, policy)
        if compaction_required is False:
            return None
        history = provider_input_from_response_items(
            validate_response_item(item) for item in state.loop_state.response_items
        )
        provider_input, _ = project_frontier_history(
            state.loop_state.compaction_initial_input[1:],
            history,
            state.next_input,
            replayed_count=state.replayed_next_input_count,
            recorded_suffix_count=state.recorded_next_input_count,
        )
        prefill = state.loop_state.compaction_prefill
        result = await compactor.compact_if_needed(
            provider_input,
            provider_input=provider_input,
            reported_active_context_tokens=state.active_context_tokens,
            compaction_required=compaction_required is True,
            input_budget=estimate_provider_input_budget(
                [instructions, *provider_input], request_overhead=state.request_overhead
            ),
            prefill_input_tokens=prefill.input_tokens if prefill else None,
            token_limit_scope=AutoCompactTokenLimitScope.BODY_AFTER_PREFIX,
            run_id="memory_consolidation",
        )
        if result.checkpoint is None:
            return None
        items = tuple(
            item.model_dump(mode="json", exclude_none=True)
            for item in result.checkpoint.replacement_history
        )
        next_input = provider_input_from_response_items(
            validate_response_item(item) for item in items
        )
        return IntentFrontierCompaction(
            next_input=next_input,
            response_items=items,
            checkpoint=result.checkpoint,
            prefill_input_tokens=estimate_provider_input_budget(
                [instructions, *next_input], request_overhead=state.request_overhead
            ).estimated_tokens,
        )

    async def save_frontier(state):
        if checkpoint and not commands.sessions:
            await checkpoint(state)

    input_kind = "request"
    if resume:
        state = resume["loop_state"]
        history = provider_input_from_response_items(
            validate_response_item(item) for item in state["response_items"]
        )
        saved_input = resume["input"]
        # Older checkpoints already contain the full replacement after compaction.
        full_input = resume.get("compacted")
        if full_input is None:
            full_input = (
                not state["compaction_initial_input"] and saved_input == history
            )
        input_kind = "compacted_history" if full_input else "replayed_history"
        restored_input, _ = project_frontier_history(
            state["compaction_initial_input"][1:],
            history,
            saved_input,
            replayed_count=len(saved_input) if full_input else 0,
        )

    try:
        async for event in loop.run(
            model=model,
            instructions=prompt,
            input=restored_input
            if resume
            else [
                {
                    "type": "message",
                    "role": "user",
                    "content": "Organize the changed conversation sources.",
                }
            ],
            resume_state=resume.get("loop_state") if resume else None,
            input_kind=input_kind,
            frontier_checkpoint_sink=save_frontier,
            reasoning={"effort": "low"},
            max_output_tokens=max_output_tokens,
            metadata={"purpose": "memory_consolidation"},
            frontier_compactor=compact,
        ):
            if organization:
                organization.updated_at = time.time()
                if (
                    isinstance(event, RuntimeAssistantMessageStart)
                    and event.phase == "commentary"
                ):
                    commentary_item = event.item_id
                    commentary_text = ""
                elif (
                    isinstance(event, RuntimeAssistantMessageDelta)
                    and event.phase == "commentary"
                ):
                    if event.item_id != commentary_item:
                        commentary_item = event.item_id
                        commentary_text = ""
                    commentary_text += event.text
                    if commentary_text.strip():
                        displayed_commentary_item = event.item_id
                        organization.commentary = commentary_text
                elif (
                    isinstance(event, RuntimeAssistantMessage)
                    and event.phase == "commentary"
                ):
                    if event.status == "completed" and event.text.strip():
                        commentary_item = event.item_id
                        commentary_text = event.text.strip()
                        displayed_commentary_item = event.item_id
                        organization.commentary = commentary_text
                    elif (
                        event.status == "retracted"
                        and event.item_id == displayed_commentary_item
                    ):
                        displayed_commentary_item = None
                        organization.commentary = None
                if isinstance(event, RuntimeContextWindowUsage):
                    organization.model_responses += 1
                elif isinstance(event, RuntimeReasoningWindowStarted):
                    organization.detail = "Generating and updating topics"
                elif isinstance(event, RuntimeToolStart):
                    organization.detail = "Reading and updating memory files"
                elif isinstance(event, RuntimeToolEnd):
                    organization.tool_calls += 1
                    organization.detail = "Processing memory updates"
            if isinstance(event, RuntimeStreamError) and organization:
                organization.detail = "Connection interrupted; retrying"
            if isinstance(event, RuntimeCompleted):
                completed = True
        if not completed:
            raise RuntimeError("memory consolidation ended without completion")
    finally:
        await commands.close()
