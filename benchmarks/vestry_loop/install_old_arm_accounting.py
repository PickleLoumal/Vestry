#!/usr/bin/env python3
"""Install the accounting-only observer into the frozen performance old arm.

This overlay is intentionally separate from ``install_old_arm_telemetry.py``.
The latter observes physical tool execution and is forbidden in the performance
profile.  This installer changes only accounting correlation and post-terminal
job observation; it refuses any target other than the exact clean source bytes
from Vestry revision ``2808954332c863f26e2659bf3dc83b1d4b0f29ce``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BASE_REVISION = "2808954332c863f26e2659bf3dc83b1d4b0f29ce"

# Every semantic seam touched or relied on by the observer is pinned.  In
# particular, the tool handler stays byte-for-byte clean and is never patched.
BASE_FILE_SHA256 = {
    "vestry/infrastructure/ai_usage.py": (
        "587c58d1ed373d1684fb9a861f8543e157d8c541ac2cd48d2b97efdd0fe8360f"
    ),
    "vestry/orchestrator/langgraph/graph.py": (
        "4586b4e13a42c8f8ccc3a50e0a3ab7d60ef09b3498926bac9b41ee2363b3b339"
    ),
    "vestry/orchestrator/langgraph/memory_extractor.py": (
        "660223c146038a62cb215cbfaaecb4e9841767aec33bfd2729965ec6efba887b"
    ),
    "vestry/orchestrator/langgraph/skill_discovery.py": (
        "04d798e209d5805135256e757392b7fc2f8ccb6fe19758905d2d06735bb6af7d"
    ),
    "vestry/orchestrator/langgraph/turn_opening.py": (
        "7d0a6e2da482d22684687bfb8863685cc0d19a56a0f7865abe79ab0f887421fb"
    ),
    "vestry/orchestrator/tool_runtime_handlers.py": (
        "0861820b783777613d6ec2ecade0d88b93f60105b3cdf0a409c0eb6dd30e96d9"
    ),
    "vestry/presentation/dependencies/providers.py": (
        "a2b8db1edd8c40bdb71d9e05f654bc6182797529fde7c70484f30a82e776993e"
    ),
    "vestry/presentation/routers/agents.py": (
        "46b5ed77c5136216b7c24e5fccf94bdce375d4a8e6addaa7aafd1712432ca15d"
    ),
    "vestry/runtime/chat_service.py": (
        "e5a7cbf995569112da9d2346db1015c0af9af600bd7bc49a6cdb2b77fb03b7e9"
    ),
    "vestry/runtime/turn_context.py": (
        "817446dc67dec661a947b4e02154a9ccc9480197fcd6a3b58f1b82033777315a"
    ),
}

OVERLAY_MARKER = "# VESTRY_OLD_ARM_ACCOUNTING_OBSERVER_V1"
CHAT_RELATIVE = Path("vestry/runtime/chat_service.py")
TURN_CONTEXT_RELATIVE = Path("vestry/runtime/turn_context.py")
AGENTS_RELATIVE = Path("vestry/presentation/routers/agents.py")
TOOL_HANDLER_RELATIVE = Path("vestry/orchestrator/tool_runtime_handlers.py")
OBSERVER_RELATIVE = Path("vestry/runtime/old_arm_accounting.py")

# Filled from the immutable template/generated patches below.  Keeping these
# values explicit makes a partially edited or independently rebuilt overlay a
# hard error rather than an unrecorded benchmark variable.
OBSERVER_MODULE_SHA256 = (
    "b04dc0a88fbb401a13e70e66a59c6344559f40993879b9cf2c980fa5f4eb3858"
)
PATCHED_CHAT_SHA256 = (
    "aa54221c105fabf3d65c10e5bd538b527d341924c3afd0970c9c75aebec40e69"
)
PATCHED_TURN_CONTEXT_SHA256 = (
    "e04a6b38a5b67d9facd867f02c3359136faea81074a6bcb543ed2fa216dde2ee"
)
PATCHED_AGENTS_SHA256 = (
    "8c2bf1b18bdbe5fc110f1f2764e3512ab19066d874bbc6ee6abb484dc1b28e11"
)


class InstallError(RuntimeError):
    """The target is not the frozen old runtime or cannot be safely patched."""


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _replace_once(source: str, old: str, new: str, *, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise InstallError(f"expected one {label} anchor, found {count}")
    return source.replace(old, new, 1)


def _patch_turn_context(source: str) -> str:
    source = _replace_once(
        source,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\n" f"{OVERLAY_MARKER}\n",
        label="turn-context overlay marker",
    )
    source = _replace_once(
        source,
        "        from vestry.runtime.model_routing import preferences_scope\n",
        "        from vestry.infrastructure.ai_usage import ai_usage_scope\n"
        "        from vestry.runtime.model_routing import preferences_scope\n",
        label="usage-scope import",
    )
    source = _replace_once(
        source,
        "            ledger_owner_scope(self.user_id),\n"
        "            actor_timezone_scope(self.timezone or DEFAULT_LEDGER_TIMEZONE),\n",
        "            ledger_owner_scope(self.user_id),\n"
        "            ai_usage_scope(\n"
        "                user_id=self.user_id,\n"
        "                run_id=self.run_id,\n"
        "                session_id=self.session_id,\n"
        "            ),\n"
        "            actor_timezone_scope(self.timezone or DEFAULT_LEDGER_TIMEZONE),\n",
        label="run-owned usage scope",
    )
    return source


def _patch_chat_service(source: str) -> str:
    source = _replace_once(
        source,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\n" f"{OVERLAY_MARKER}\n",
        label="chat-service overlay marker",
    )
    source = _replace_once(
        source,
        "from vestry.runtime.model_routing import (\n",
        "from vestry.runtime.old_arm_accounting import (\n"
        "    OldArmAccountingObserver,\n"
        "    OldArmAccountingJob,\n"
        ")\n"
        "from vestry.runtime.model_routing import (\n",
        label="accounting observer import",
    )
    source = _replace_once(
        source,
        "        self._onboarding_facade_factory = onboarding_facade_factory\n",
        "        self._onboarding_facade_factory = onboarding_facade_factory\n"
        "        self._accounting_observer = OldArmAccountingObserver(\n"
        "            memory_service=memory_service\n"
        "        )\n",
        label="observer construction",
    )
    source = _replace_once(
        source,
        "        data_user_id = user_id or actor\n"
        "        if self._memory_service is not None:\n",
        "        data_user_id = user_id or actor\n"
        "        self._accounting_observer.ensure_run(\n"
        "            user_id=data_user_id,\n"
        "            session_id=session_id,\n"
        "            run_id=trace_run_id,\n"
        "        )\n"
        "        if self._memory_service is not None:\n",
        label="primary run declaration",
    )
    source = _replace_once(
        source,
        "            await self._maybe_schedule_session_title_generation(\n"
        "                session_id=session_id,\n",
        "            await self._maybe_schedule_session_title_generation(\n"
        "                run_id=trace_run_id,\n"
        "                session_id=session_id,\n",
        label="title run ownership",
    )
    source = _replace_once(
        source,
        "                self._maybe_schedule_memory_extraction(\n"
        "                    user_id=actor,\n"
        "                    session_id=session_id,\n"
        "                    query=query,\n"
        "                    events=stream_events,\n"
        "                )\n\n"
        "    async def stream_edit(\n",
        "                self._maybe_schedule_memory_extraction(\n"
        "                    run_id=request.run_id,\n"
        "                    user_id=actor,\n"
        "                    session_id=session_id,\n"
        "                    query=query,\n"
        "                    events=stream_events,\n"
        "                )\n"
        "            await self._accounting_observer.after_client_terminal(\n"
        "                user_id=data_user_id,\n"
        "                session_id=session_id,\n"
        "                run_id=request.run_id,\n"
        "                events=stream_events,\n"
        "            )\n\n"
        "    async def stream_edit(\n",
        label="primary post-terminal seal",
    )
    source = _replace_once(
        source,
        "        run_id = pending.run_id\n"
        "        if not isinstance(pending.attribution_snapshot, Mapping):\n",
        "        run_id = pending.run_id\n"
        "        self._accounting_observer.ensure_run(\n"
        "            user_id=data_user_id,\n"
        "            session_id=session_id,\n"
        "            run_id=run_id,\n"
        "        )\n"
        "        if not isinstance(pending.attribution_snapshot, Mapping):\n",
        label="permission-resume run declaration",
    )
    source = _replace_once(
        source,
        "                self._maybe_schedule_memory_extraction(\n"
        "                    user_id=actor,\n"
        "                    session_id=session_id,\n"
        "                    query=query,\n"
        "                    events=stream_events,\n"
        "                )\n"
        "        except Exception:\n",
        "                self._maybe_schedule_memory_extraction(\n"
        "                    run_id=run_id,\n"
        "                    user_id=actor,\n"
        "                    session_id=session_id,\n"
        "                    query=query,\n"
        "                    events=stream_events,\n"
        "                )\n"
        "            await self._accounting_observer.after_client_terminal(\n"
        "                user_id=data_user_id,\n"
        "                session_id=session_id,\n"
        "                run_id=run_id,\n"
        "                events=stream_events,\n"
        "            )\n"
        "        except Exception:\n",
        label="permission-resume post-terminal seal",
    )
    source = _replace_once(
        source,
        "    def _maybe_schedule_memory_extraction(\n"
        "        self,\n"
        "        *,\n"
        "        user_id: str,\n",
        "    def _maybe_schedule_memory_extraction(\n"
        "        self,\n"
        "        *,\n"
        "        run_id: str,\n"
        "        user_id: str,\n",
        label="memory scheduler run signature",
    )
    source = _replace_once(
        source,
        "        task = loop.create_task(\n"
        "            self._safe_extractor_run(\n"
        "                extractor=extractor,\n"
        "                user_id=user_id,\n",
        "        accounting_job = self._accounting_observer.declare_job(\n"
        "            run_id=run_id, job_kind=\"memory_extractor\"\n"
        "        )\n"
        "        task = loop.create_task(\n"
        "            self._safe_extractor_run(\n"
        "                extractor=extractor,\n"
        "                run_id=run_id,\n"
        "                user_id=user_id,\n",
        label="memory job declaration",
    )
    source = _replace_once(
        source,
        "                skip_reason=skip_reason,\n"
        "            ),\n"
        "            name=f\"memory-extract-{session_id}\",\n",
        "                skip_reason=skip_reason,\n"
        "                accounting_job=accounting_job,\n"
        "            ),\n"
        "            name=f\"memory-extract-{session_id}\",\n",
        label="memory job binding",
    )
    source = _replace_once(
        source,
        "    async def _safe_extractor_run(\n"
        "        self,\n"
        "        *,\n"
        "        extractor: MemoryExtractorNodeService,\n"
        "        user_id: str,\n",
        "    async def _safe_extractor_run(\n"
        "        self,\n"
        "        *,\n"
        "        extractor: MemoryExtractorNodeService,\n"
        "        run_id: str,\n"
        "        user_id: str,\n",
        label="memory runner run signature",
    )
    source = _replace_once(
        source,
        "        messages: list[dict[str, Any]],\n"
        "        skip_reason: str | None,\n"
        "    ) -> None:\n"
        "        try:\n"
        "            result = await extractor.run(\n"
        "                user_id=user_id,\n"
        "                session_id=session_id,\n"
        "                messages_since_cursor=messages,\n"
        "                skip_reason=skip_reason,\n"
        "            )\n",
        "        messages: list[dict[str, Any]],\n"
        "        skip_reason: str | None,\n"
        "        accounting_job: OldArmAccountingJob,\n"
        "    ) -> None:\n"
        "        await accounting_job.mark_running()\n"
        "        try:\n"
        "            from vestry.infrastructure.ai_usage import ai_usage_scope\n\n"
        "            with ai_usage_scope(\n"
        "                user_id=user_id,\n"
        "                scenario=\"memory_extractor\",\n"
        "                run_id=run_id,\n"
        "                session_id=session_id,\n"
        "            ):\n"
        "                result = await extractor.run(\n"
        "                    user_id=user_id,\n"
        "                    session_id=session_id,\n"
        "                    messages_since_cursor=messages,\n"
        "                    skip_reason=skip_reason,\n"
        "                )\n",
        label="memory usage and job scope",
    )
    source = _replace_once(
        source,
        "                ops_proposed=result.ops_proposed,\n"
        "            )\n"
        "        except Exception as exc:\n",
        "                ops_proposed=result.ops_proposed,\n"
        "            )\n"
        "            if result.status == \"error\":\n"
        "                await accounting_job.mark_failed()\n"
        "            else:\n"
        "                await accounting_job.mark_completed_after_glm_usage(\n"
        "                    scenario=\"memory_extractor\"\n"
        "                )\n"
        "        except asyncio.CancelledError:\n"
        "            await accounting_job.mark_cancelled()\n"
        "            raise\n"
        "        except Exception as exc:\n"
        "            await accounting_job.mark_failed()\n",
        label="memory terminal job state",
    )
    source = _replace_once(
        source,
        "    async def _maybe_schedule_session_title_generation(\n"
        "        self,\n"
        "        *,\n"
        "        session_id: str,\n",
        "    async def _maybe_schedule_session_title_generation(\n"
        "        self,\n"
        "        *,\n"
        "        run_id: str,\n"
        "        session_id: str,\n",
        label="title scheduler run signature",
    )
    source = _replace_once(
        source,
        "        task = loop.create_task(\n"
        "            self._safe_session_title_generation(\n"
        "                session_id=session_id,\n",
        "        accounting_job = self._accounting_observer.declare_job(\n"
        "            run_id=run_id, job_kind=\"session_title\"\n"
        "        )\n"
        "        task = loop.create_task(\n"
        "            self._safe_session_title_generation(\n"
        "                run_id=run_id,\n"
        "                session_id=session_id,\n",
        label="title job declaration",
    )
    source = _replace_once(
        source,
        "                assistant_response_excerpt=assistant_response_excerpt,\n"
        "            ),\n"
        "            name=f\"session-title-{session_id}\",\n",
        "                assistant_response_excerpt=assistant_response_excerpt,\n"
        "                accounting_job=accounting_job,\n"
        "            ),\n"
        "            name=f\"session-title-{session_id}\",\n",
        label="title job binding",
    )
    source = _replace_once(
        source,
        "    async def _safe_session_title_generation(\n"
        "        self,\n"
        "        *,\n"
        "        session_id: str,\n",
        "    async def _safe_session_title_generation(\n"
        "        self,\n"
        "        *,\n"
        "        run_id: str,\n"
        "        session_id: str,\n",
        label="title runner run signature",
    )
    source = _replace_once(
        source,
        "    async def _safe_session_title_generation(\n"
        "        self,\n"
        "        *,\n"
        "        run_id: str,\n"
        "        session_id: str,\n"
        "        user_id: str | None,\n"
        "        first_user_query: str,\n"
        "        assistant_response_excerpt: str,\n"
        "    ) -> None:\n",
        "    async def _safe_session_title_generation(\n"
        "        self,\n"
        "        *,\n"
        "        run_id: str,\n"
        "        session_id: str,\n"
        "        user_id: str | None,\n"
        "        first_user_query: str,\n"
        "        assistant_response_excerpt: str,\n"
        "        accounting_job: OldArmAccountingJob,\n"
        "    ) -> None:\n",
        label="title job signature",
    )
    source = _replace_once(
        source,
        "        try:\n"
        "            from vestry.infrastructure.ai_usage import ai_usage_scope\n\n"
        "            with ai_usage_scope(\n"
        "                user_id=user_id,\n"
        "                scenario=\"session_title\",\n"
        "                session_id=session_id,\n",
        "        await accounting_job.mark_running()\n"
        "        try:\n"
        "            from vestry.infrastructure.ai_usage import ai_usage_scope\n\n"
        "            with ai_usage_scope(\n"
        "                user_id=user_id,\n"
        "                scenario=\"session_title\",\n"
        "                run_id=run_id,\n"
        "                session_id=session_id,\n",
        label="title usage and job scope",
    )
    source = _replace_once(
        source,
        "                user_id=user_id,\n"
        "            )\n"
        "        except Exception as exc:\n"
        "            logger.warning(\n"
        "                \"session_title_generation_failed\",\n",
        "                user_id=user_id,\n"
        "            )\n"
        "            await accounting_job.mark_completed_after_glm_usage(\n"
        "                scenario=\"session_title\"\n"
        "            )\n"
        "        except asyncio.CancelledError:\n"
        "            await accounting_job.mark_cancelled()\n"
        "            raise\n"
        "        except Exception as exc:\n"
        "            await accounting_job.mark_failed()\n"
        "            logger.warning(\n"
        "                \"session_title_generation_failed\",\n",
        label="title terminal job state",
    )
    return source


def _patch_agents(source: str) -> str:
    source = _replace_once(
        source,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\n" f"{OVERLAY_MARKER}\n",
        label="agents-router overlay marker",
    )
    source = _replace_once(
        source,
        "from vestry.runtime.model_routing import (\n",
        "from vestry.runtime.old_arm_accounting import RunAccountingBarrierStore\n"
        "from vestry.runtime.model_routing import (\n",
        label="accounting store import",
    )
    anchor = (
        "\n\n@router.put(\n"
        "    \"/sessions/{session_id}/interactions/{interaction_id}/feedback\",\n"
    )
    endpoint = '''

@router.get("/runs/{run_id}/accounting-barrier")
async def get_run_accounting_barrier(
    run_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> dict[str, object]:
    """Return the payload-free, run-owned post-terminal accounting frontier."""

    if memory_service is None:
        raise HTTPException(status_code=503, detail="Memory service unavailable")
    try:
        snapshot = await RunAccountingBarrierStore(
            memory_service=memory_service
        ).get_snapshot(user_id=current_user.actor, run_id=run_id)
    except Exception as exc:
        logger.warning(
            "old_arm_accounting_barrier_read_failed",
            run_id=run_id,
            error=str(exc),
        )
        raise HTTPException(
            status_code=503, detail="Accounting barrier unavailable"
        ) from exc
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Accounting barrier not found")
    return snapshot.to_public_dict()
'''
    source = _replace_once(
        source,
        anchor,
        endpoint + anchor,
        label="accounting barrier endpoint",
    )
    return source


def _atomic_write(path: Path, payload: bytes, *, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(mode)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _compile(path: Path, payload: bytes) -> None:
    try:
        compile(payload, str(path), "exec")
    except SyntaxError as exc:
        raise InstallError(f"patched source does not compile: {path}") from exc


def _percentile(values: list[int], percentile: float) -> int:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * percentile)))
    return ordered[index]


async def _calibrate_local_overhead(
    observer_module: Any,
    *,
    iterations: int,
) -> dict[str, object]:
    if iterations < 100:
        raise InstallError("calibration requires at least 100 iterations")
    warmups = max(25, min(500, iterations // 10))
    control: list[int] = []
    observed: list[int] = []
    sink = 0
    for index in range(warmups + iterations):
        started = time.perf_counter_ns()
        sink ^= hash(("run", index, "session_title"))
        control_elapsed = time.perf_counter_ns() - started

        started = time.perf_counter_ns()
        ledger = observer_module.LocalJobLedger.for_calibration(run_id=f"run-{index}")
        job = ledger.declare(job_kind="session_title")
        job.mark_running_local()
        job.mark_completed_local()
        observed_elapsed = time.perf_counter_ns() - started
        sink ^= len(job.job_id)
        if index >= warmups:
            control.append(control_elapsed)
            observed.append(observed_elapsed)
    del sink
    deltas = [
        max(0, candidate - baseline)
        for baseline, candidate in zip(control, observed, strict=True)
    ]
    return {
        "iterations": iterations,
        "metric": "pre_terminal_local_job_tracking",
        "observer_p50_us": round(_percentile(observed, 0.50) / 1000, 3),
        "observer_p95_us": round(_percentile(observed, 0.95) / 1000, 3),
        "overhead_p50_us": round(_percentile(deltas, 0.50) / 1000, 3),
        "overhead_p95_us": round(_percentile(deltas, 0.95) / 1000, 3),
        "paired_overhead_mean_us": round(statistics.fmean(deltas) / 1000, 3),
        "warmups": warmups,
    }


def _load_module(path: Path) -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location("vestry_old_arm_accounting_cal", path)
    if spec is None or spec.loader is None:
        raise InstallError("cannot load accounting observer for calibration")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def install(
    source_dir: Path,
    *,
    source_revision: str,
    check_only: bool = False,
    calibration_iterations: int = 2_000,
) -> dict[str, object]:
    source_dir = source_dir.expanduser().resolve()
    if source_revision != BASE_REVISION:
        raise InstallError(
            f"source revision must be the frozen old SHA {BASE_REVISION}"
        )

    paths = {relative: source_dir / relative for relative in BASE_FILE_SHA256}
    template_path = Path(__file__).with_name("old_arm_accounting.py")
    for path in (*paths.values(), template_path):
        if not path.is_file():
            raise InstallError(f"required source file is missing: {path}")

    template_bytes = template_path.read_bytes()
    if _sha256(template_bytes) != OBSERVER_MODULE_SHA256:
        raise InstallError("old-arm accounting observer template integrity failed")

    chat_path = source_dir / CHAT_RELATIVE
    context_path = source_dir / TURN_CONTEXT_RELATIVE
    agents_path = source_dir / AGENTS_RELATIVE
    observer_path = source_dir / OBSERVER_RELATIVE
    installed = OVERLAY_MARKER in chat_path.read_text(encoding="utf-8")

    if installed:
        expected_installed = {
            CHAT_RELATIVE.as_posix(): PATCHED_CHAT_SHA256,
            TURN_CONTEXT_RELATIVE.as_posix(): PATCHED_TURN_CONTEXT_SHA256,
            AGENTS_RELATIVE.as_posix(): PATCHED_AGENTS_SHA256,
            OBSERVER_RELATIVE.as_posix(): OBSERVER_MODULE_SHA256,
            TOOL_HANDLER_RELATIVE.as_posix(): BASE_FILE_SHA256[
                TOOL_HANDLER_RELATIVE.as_posix()
            ],
        }
        for relative, expected in expected_installed.items():
            path = source_dir / relative
            if not path.is_file() or _sha256(path.read_bytes()) != expected:
                raise InstallError(f"installed accounting overlay drift: {relative}")
        patched = {
            CHAT_RELATIVE: chat_path.read_bytes(),
            TURN_CONTEXT_RELATIVE: context_path.read_bytes(),
            AGENTS_RELATIVE: agents_path.read_bytes(),
        }
        mode = "already_installed"
    else:
        if observer_path.exists():
            raise InstallError("observer module exists in an unpatched target")
        for relative, expected in BASE_FILE_SHA256.items():
            actual = _sha256(paths[relative].read_bytes())
            if actual != expected:
                raise InstallError(
                    f"{relative} is not the frozen clean old-arm source"
                )
        patched = {
            CHAT_RELATIVE: _patch_chat_service(
                chat_path.read_text(encoding="utf-8")
            ).encode("utf-8"),
            TURN_CONTEXT_RELATIVE: _patch_turn_context(
                context_path.read_text(encoding="utf-8")
            ).encode("utf-8"),
            AGENTS_RELATIVE: _patch_agents(
                agents_path.read_text(encoding="utf-8")
            ).encode("utf-8"),
        }
        expected_patched = {
            CHAT_RELATIVE: PATCHED_CHAT_SHA256,
            TURN_CONTEXT_RELATIVE: PATCHED_TURN_CONTEXT_SHA256,
            AGENTS_RELATIVE: PATCHED_AGENTS_SHA256,
        }
        for relative, payload in patched.items():
            if _sha256(payload) != expected_patched[relative]:
                raise InstallError(f"generated overlay integrity failed: {relative}")
        mode = "validated" if check_only else "installed"

    for relative, payload in patched.items():
        _compile(source_dir / relative, payload)
    _compile(observer_path, template_bytes)

    if not check_only and not installed:
        _atomic_write(observer_path, template_bytes, mode=0o644)
        for relative, payload in patched.items():
            target = source_dir / relative
            _atomic_write(target, payload, mode=target.stat().st_mode & 0o777)

    # The provider/tool semantic boundary is an explicit invariant, not an
    # implication of the patch anchors.
    tool_handler_sha = _sha256((source_dir / TOOL_HANDLER_RELATIVE).read_bytes())
    if tool_handler_sha != BASE_FILE_SHA256[TOOL_HANDLER_RELATIVE.as_posix()]:
        raise InstallError("tool runtime changed while installing accounting observer")

    observer_module = _load_module(template_path)
    contract_sha = observer_module.ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT
    implementation_descriptor = {
        "base_revision": BASE_REVISION,
        "contract_sha256": contract_sha,
        "files": {
            relative.as_posix(): _sha256(payload)
            for relative, payload in sorted(
                {**patched, OBSERVER_RELATIVE: template_bytes}.items(),
                key=lambda item: item[0].as_posix(),
            )
        },
        "tool_handler_sha256": tool_handler_sha,
    }
    implementation_sha = _sha256(_canonical_json(implementation_descriptor))
    calibration = asyncio.run(
        _calibrate_local_overhead(
            observer_module,
            iterations=calibration_iterations,
        )
    )
    calibration_receipt = {
        **calibration,
        "base_revision": BASE_REVISION,
        "contract_sha256": contract_sha,
        "implementation_sha256": implementation_sha,
    }
    calibration_sha = _sha256(_canonical_json(calibration_receipt))
    return {
        "base_revision": BASE_REVISION,
        "calibration_receipt": calibration_receipt,
        "calibration_receipt_sha256": calibration_sha,
        "contract_sha256": contract_sha,
        "implementation_sha256": implementation_sha,
        "mode": mode,
        "patched_file_sha256": implementation_descriptor["files"],
        "source_dir": str(source_dir),
        "tool_handler_sha256": tool_handler_sha,
    }


def restore(
    source_dir: Path,
    *,
    clean_source_dir: Path,
    source_revision: str,
) -> dict[str, object]:
    """Restore only the exact installed overlay from a verified clean archive."""

    if source_revision != BASE_REVISION:
        raise InstallError(
            f"source revision must be the frozen old SHA {BASE_REVISION}"
        )
    target = source_dir.expanduser().resolve()
    clean = clean_source_dir.expanduser().resolve()
    if target == clean:
        raise InstallError("restore source must be a separate clean archive")

    expected_installed = {
        CHAT_RELATIVE: PATCHED_CHAT_SHA256,
        TURN_CONTEXT_RELATIVE: PATCHED_TURN_CONTEXT_SHA256,
        AGENTS_RELATIVE: PATCHED_AGENTS_SHA256,
        OBSERVER_RELATIVE: OBSERVER_MODULE_SHA256,
        TOOL_HANDLER_RELATIVE: BASE_FILE_SHA256[TOOL_HANDLER_RELATIVE.as_posix()],
    }
    for relative, expected in expected_installed.items():
        path = target / relative
        if not path.is_file() or _sha256(path.read_bytes()) != expected:
            raise InstallError(f"refusing restore from drifted target: {relative}")
    for relative, expected in BASE_FILE_SHA256.items():
        path = clean / relative
        if not path.is_file() or _sha256(path.read_bytes()) != expected:
            raise InstallError(f"restore archive is not clean: {relative}")

    for relative in (CHAT_RELATIVE, TURN_CONTEXT_RELATIVE, AGENTS_RELATIVE):
        target_path = target / relative
        _atomic_write(
            target_path,
            (clean / relative).read_bytes(),
            mode=target_path.stat().st_mode & 0o777,
        )
    observer_path = target / OBSERVER_RELATIVE
    observer_path.unlink()

    restored = {
        relative: _sha256((target / relative).read_bytes())
        for relative in BASE_FILE_SHA256
    }
    if restored != BASE_FILE_SHA256:
        raise InstallError("restored old arm does not match the frozen source")
    receipt = {
        "base_revision": BASE_REVISION,
        "mode": "restored",
        "restored_file_sha256": restored,
        "source_dir": str(target),
    }
    return {
        **receipt,
        "restore_receipt_sha256": _sha256(_canonical_json(receipt)),
    }


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument(
        "--source-revision",
        default=BASE_REVISION,
        help="Declared clean source SHA; must equal the frozen baseline.",
    )
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--calibration-iterations", type=int, default=2_000)
    parser.add_argument(
        "--restore-from",
        type=Path,
        help="Restore an exact installed target from a second clean archive.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.restore_from is not None:
            if args.check_only:
                raise InstallError(
                    "--check-only cannot be combined with --restore-from"
                )
            result = restore(
                args.source_dir,
                clean_source_dir=args.restore_from,
                source_revision=args.source_revision,
            )
        else:
            result = install(
                args.source_dir,
                source_revision=args.source_revision,
                check_only=args.check_only,
                calibration_iterations=args.calibration_iterations,
            )
    except (InstallError, OSError, UnicodeError, RuntimeError) as exc:
        print(f"old-arm accounting install failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
