"""Maintained knowledge wiki on the existing actor-scoped memory lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import sentry_sdk

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseCompleted,
)
from vestry.infrastructure.sentry_telemetry import runtime_trace_id
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.runtime.loop.model_loop import _response_terminal_disposition
from vestry.runtime.model_routing.catalog import ModelSlot
from vestry.runtime.model_routing.clients import resolve_provider_client
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)
from vestry.runtime.providers.contracts import ProviderName

from . import wiki
from .config import (
    CONCURRENCY_LIMIT,
    JOB_HEARTBEAT_SECONDS,
    ROLLOUT_SUMMARY_MAX_BYTES,
    MemoryConfig,
)
from .contracts import EXTRACTION_OUTPUT_SCHEMA, ExtractionOutput
from .history import MemoryHistory
from .local import LocalMemories
from .prompts import consolidation_prompt, extraction_input, read_context, render
from .rollout import redact_secrets, serialize_tiered_input, token_limit
from .store import PHASE2, STAGE1, MemoryStore
from .text import truncate_text
from .verification import verify_knowledge
from .worker import consolidate
from .workspace import (
    clear_workspace,
    ensure_layout,
    migrate_workspace,
    prepare_workspace,
    publish_workspace,
    reset_baseline,
    sync_summaries,
    valid_summary,
    validate_artifacts,
    workspace_diff,
    write_workspace_diff,
)

logger = get_logger(__name__)


async def _workspace_io(operation, *args, **kwargs):
    # Cancelling to_thread does not stop its writer. Join it before a temporary
    # workspace can be removed or a lease released to the next worker.
    task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.gather(task, return_exceptions=True)
        raise


class Memories:
    def __init__(
        self,
        *,
        root: Path,
        runtime,
        control,
        providers,
        config: MemoryConfig,
        parent_policy: str = "managed",
        online_user_ids: Callable[[], tuple[str, ...]] | None = None,
    ) -> None:
        self.root, self.runtime, self.control = root, runtime, control
        self.providers, self.config, self.parent_policy = (
            providers,
            config,
            parent_policy,
        )
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._organizations: dict[str, wiki.WikiOrganization] = {}
        self._online_user_ids = online_user_ids

    def is_online(self, user_id: str) -> bool:
        return self._online_user_ids is None or user_id in self._online_user_ids()

    def has_update_work(self) -> bool:
        return any(not task.done() for task in self._tasks.values())

    async def set_online(self, user_id: str, online: bool) -> None:
        if online:
            self.store(user_id).recover_abandoned_jobs()
            organization = self.organization(user_id)
            if organization is not None and organization.stage == "queued":
                self.schedule_consolidation(user_id)
            else:
                self.start(user_id, "memory-maintenance")
            return
        tasks = [task for (owner, _), task in self._tasks.items() if owner == user_id]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def run_forever(
        self, *, stop: asyncio.Event, poll_interval_seconds: float = 60
    ) -> None:
        while not stop.is_set():
            for user_id in self._online_user_ids() if self._online_user_ids else ():
                await self.set_online(user_id, True)
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=poll_interval_seconds)

    def home(self, user_id: str) -> Path:
        if not user_id:
            raise ValueError("memory requires an authenticated actor")
        return self.root / hashlib.sha256(user_id.encode()).hexdigest()

    def files(self, user_id: str) -> LocalMemories:
        return LocalMemories(self.home(user_id) / "memories")

    def store(self, user_id: str) -> MemoryStore:
        return MemoryStore(self.home(user_id) / "memories.sqlite")

    def history(self, user_id: str) -> MemoryHistory:
        return MemoryHistory(
            runtime=self.runtime,
            control=self.control,
            user_id=user_id,
            home=self.home(user_id),
        )

    def context(self, user_id: str) -> list[dict]:
        root = self.files(user_id).root
        return (
            read_context(root)
            if self.config.use_memories and wiki.preferences(root).use_in_answers
            else []
        )

    async def readiness(self, user_id: str, minimum: int = 20) -> dict:
        if not 1 <= minimum <= 4096:
            raise ValueError("minConsolidatedThreads must be between 1 and 4096")
        count = await asyncio.to_thread(self.store(user_id).max_consolidated_threads)
        try:
            summary = await asyncio.to_thread(
                (self.files(user_id).root / "memory_summary.md").read_text
            )
        except (OSError, UnicodeError):
            summary = ""
        return {
            "v2_consolidated_threads": count,
            "v2_ready": count >= minimum and valid_summary(summary),
        }

    async def mark_external_context(self, user_id: str, thread_id: str) -> None:
        if self.config.disable_on_external_context:
            await self.history(user_id).set_mode(thread_id, "polluted")
            await asyncio.to_thread(
                self.store(user_id).enqueue_forgetting_if_selected, thread_id
            )

    async def reset(self, user_id: str) -> None:
        await asyncio.to_thread(self.store(user_id).clear)
        await asyncio.to_thread(clear_workspace, self.files(user_id).root)

    async def delete_thread(self, user_id: str, thread_id: str) -> None:
        task = self._tasks.pop((user_id, thread_id), None)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await asyncio.to_thread(self.store(user_id).delete_thread, thread_id)
        (self.home(user_id) / "rollouts" / f"{thread_id}.jsonl").unlink(missing_ok=True)

    async def record_usage(self, user_id: str, citation) -> None:
        try:
            await asyncio.to_thread(
                self.store(user_id).record_usage, citation.thread_ids()
            )
        except Exception:
            logger.warning("memory_usage_record_failed", exc_info=True)

    def start(
        self,
        user_id: str,
        thread_id: str,
        *,
        ephemeral: bool = False,
        is_root: bool = True,
    ) -> None:
        key = (user_id, "maintenance")
        if (
            ephemeral
            or not is_root
            or not self.config.generate_memories
            or not self.is_online(user_id)
            or key in self._tasks
        ):
            return
        if not wiki.preferences(self.files(user_id).root).learn_from_conversations:
            return
        task = asyncio.create_task(
            self.run_startup(user_id, thread_id), name=f"memories-{thread_id}"
        )
        self._tasks[key] = task
        task.add_done_callback(
            lambda finished: self._tasks.pop(key, None)
            if self._tasks.get(key) is finished
            else None
        )

    async def run_startup(self, user_id: str, thread_id: str) -> None:
        with (
            ledger_owner_scope(user_id),
            ai_usage_scope(
                user_id=user_id,
                scenario="memory_generation",
                run_id=str(uuid4()),
                session_id=thread_id,
            ),
        ):
            root, store, history = (
                self.files(user_id).root,
                self.store(user_id),
                self.history(user_id),
            )
            claimed = []
            try:
                if not self.is_online(user_id):
                    return
                await asyncio.to_thread(ensure_layout, root)
                # Durable knowledge is not forgotten merely because it was unused.
                # Native quota check applies only to Codex-auth rate limits. Vestry's
                # configured providers supply no such quota snapshot: native None=>allow.
                candidates = await history.enabled_threads(
                    current_thread=thread_id, candidates=self.config
                )
                for row in candidates.values():
                    if len(claimed) >= self.config.max_rollouts_per_startup:
                        break
                    claim = await asyncio.to_thread(
                        store.claim_stage1,
                        row["thread_id"],
                        f"{os.getpid()}:{thread_id}",
                        row["source_updated_at"],
                        max_running_jobs=self.config.max_rollouts_per_startup,
                    )
                    if claim.status == "claimed":
                        claimed.append((row, claim.ownership_token))
                semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)

                async def extract(row, token):
                    async with semaphore:
                        await self._extract(user_id, row, token)

                await asyncio.gather(*(extract(row, token) for row, token in claimed))
                if self.is_online(user_id) and store.status()["jobs"]:
                    await self.consolidate(user_id, thread_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Upstream background generation failure does not cancel foreground chat.
                logger.exception(
                    "memory_startup_failed",
                    user_id=user_id,
                    thread_id=thread_id,
                    stage="memory_startup",
                )
            finally:
                for row, token in claimed:
                    store.release_job(STAGE1, row["thread_id"], token)

    async def _extract(self, user_id: str, row: dict, token: str) -> None:
        store, thread_id = self.store(user_id), row["thread_id"]
        diagnostics = {
            "run_id": str(uuid4()),
            "user_id": user_id,
            "thread_id": thread_id,
            "stage": "memory_extraction",
            "delta_count": 0,
            "done_count": 0,
            "done_messages": [],
            "deltas": [],
        }
        with (
            set_runtime_identity(
                user_id=user_id, session_id=thread_id, run_id=diagnostics["run_id"]
            ),
            sentry_sdk.isolation_scope() as scope,
            sentry_sdk.start_transaction(
                name="Memory extraction",
                op="background.memory",
                trace_id=runtime_trace_id(diagnostics["run_id"]),
            ),
        ):
            scope.set_tag("run_id", diagnostics["run_id"])
            scope.set_tag("user_id", user_id)
            scope.set_tag("thread_id", thread_id)
            result, completion = "", None
            try:
                with provider_credentials_scope(
                    await load_actor_provider_credentials(user_id)
                ):
                    client, binding = resolve_provider_client(
                        ModelSlot.MEMORY_EXTRACTION,
                        provider_registry=self.providers,
                    )
                    diagnostics.update(provider=binding.provider, model=binding.model)
                    resolved = self.providers.resolve(
                        provider=ProviderName(binding.provider),
                        provider_model=binding.model,
                    )
                    info = resolved.model_info
                    budget = token_limit(
                        info.resolved_context_window() if info else None,
                        info.effective_context_window_percent if info else 95,
                    )
                    items = await self.history(user_id).export(thread_id)
                    contents = serialize_tiered_input(items, budget)
                    stream = await client.create(
                        model=binding.model,
                        instructions=render("stage_one_system.md"),
                        input=extraction_input(
                            rollout_path=row["rollout_path"],
                            cwd=row["cwd"],
                            git_branch=row["git_branch"],
                            contents=contents,
                        ),
                        reasoning={"effort": "low"},
                        max_output_tokens=None,
                        stream=True,
                        text={
                            "format": {
                                "type": "json_schema",
                                "name": "memory_extraction",
                                "strict": True,
                                "schema": EXTRACTION_OUTPUT_SCHEMA,
                            }
                        },
                    )
                    async for event in stream:
                        if isinstance(event, ResponseAssistantMessageDelta):
                            diagnostics["delta_count"] += 1
                            diagnostics["deltas"].append(asdict(event))
                            result += event.text
                        elif isinstance(event, ResponseAssistantMessageDone):
                            diagnostics["done_count"] += 1
                            diagnostics["done_messages"].append(asdict(event))
                            if not result:
                                result = event.text
                        elif isinstance(event, ResponseCompleted):
                            completion = event
                            break
                    if (
                        completion is None
                        or _response_terminal_disposition(completion) != "completed"
                    ):
                        raise RuntimeError("memory extraction did not complete")
                    output = ExtractionOutput.model_validate_json(result)
                    summary = truncate_text(
                        redact_secrets(output.rollout_summary),
                        ROLLOUT_SUMMARY_MAX_BYTES,
                    )
                    await asyncio.to_thread(
                        store.finish_stage1,
                        thread_id,
                        token,
                        row["source_updated_at"],
                        summary=summary,
                        slug=redact_secrets(output.rollout_slug),
                    )
            except asyncio.CancelledError:
                store.release_job(STAGE1, thread_id, token)
                raise
            except (httpx.TransportError, ConnectionError, TimeoutError):
                store.release_job(STAGE1, thread_id, token)
                logger.info(
                    "memory_extraction_waiting_for_connection",
                    user_id=user_id,
                    thread_id=thread_id,
                )
            except Exception as exc:
                diagnostics.update(
                    assembled_response=result,
                    response_bytes=len(result.encode()),
                    completion=asdict(completion) if completion else None,
                )
                logger.exception(
                    "memory_extraction_failed",
                    thread_id=thread_id,
                    user_id=user_id,
                    run_id=diagnostics["run_id"],
                    stage="memory_extraction",
                    provider=diagnostics.get("provider"),
                    model=diagnostics.get("model"),
                    diagnostics=diagnostics,
                )
                await asyncio.to_thread(store.fail_stage1, thread_id, token, str(exc))

    def organization(self, user_id: str) -> wiki.WikiOrganization | None:
        return self._organizations.get(user_id)

    def schedule_consolidation(self, user_id: str) -> wiki.WikiOrganization:
        """UI organization is background work owned by the existing task lifecycle."""
        key = (user_id, "knowledge-organization")
        if key in self._tasks and not self._tasks[key].done():
            return self._organizations[user_id]
        organization = self._organizations.get(user_id)
        if organization is None or organization.stage != "queued":
            organization = wiki.WikiOrganization(id=str(uuid4()))
            self.store(user_id).enqueue_consolidation()
        self._organizations[user_id] = organization
        if not self.is_online(user_id):
            organization.detail = "Waiting for Vestry to be open and online"
            organization.updated_at = time.time()
            return organization
        organization.detail = "Waiting to start"
        organization.updated_at = time.time()
        task = asyncio.create_task(
            self.consolidate(user_id, user_requested=True, organization=organization)
        )
        self._tasks[key] = task

        def finished(task):
            if self._tasks.get(key) is task:
                self._tasks.pop(key, None)
            if task.cancelled() and organization.stage not in {
                "completed",
                "failed",
                "cancelled",
            }:
                organization.stage = (
                    "cancelled" if self.is_online(user_id) else "queued"
                )
                organization.detail = (
                    "Memory organization stopped"
                    if self.is_online(user_id)
                    else "Waiting for Vestry to be open and online"
                )
                organization.updated_at = time.time()
            elif not task.cancelled() and (error := task.exception()) is not None:
                organization.stage = "failed"
                organization.detail = "Could not start the memory update"
                organization.updated_at = time.time()
                logger.error(
                    "memory_organization_failed",
                    user_id=user_id,
                    exc_info=(type(error), error, error.__traceback__),
                )

        task.add_done_callback(finished)
        return organization

    async def consolidate(
        self,
        user_id: str,
        worker_id: str | None = None,
        *,
        user_requested: bool = False,
        organization: wiki.WikiOrganization | None = None,
    ) -> str:
        run_id = organization.id if organization else str(uuid4())
        diagnostics = {"run_id": run_id, "user_id": user_id, "stage": "memory_claim"}
        worker_id = worker_id or str(uuid4())
        with (
            ledger_owner_scope(user_id),
            ai_usage_scope(
                user_id=user_id,
                scenario="memory_generation",
                run_id=run_id,
                session_id=worker_id,
            ),
            set_runtime_identity(user_id=user_id, session_id=worker_id, run_id=run_id),
            sentry_sdk.isolation_scope() as scope,
            sentry_sdk.start_transaction(
                name="Memory consolidation",
                op="background.memory",
                trace_id=runtime_trace_id(run_id),
            ),
        ):
            scope.set_tag("run_id", run_id)
            scope.set_tag("user_id", user_id)
            store, published_root = self.store(user_id), self.files(user_id).root
            while True:
                # Adopt the claimed lease before the next cancellation boundary.
                claim = store.claim_phase2(
                    f"{os.getpid()}:{worker_id}", user_requested=user_requested
                )
                if not user_requested or claim.status != "skipped_running":
                    break
                # Serialize edits with the existing durable consolidation lease.
                # Do not write notes while another worker is resetting its baseline.
                if organization:
                    organization.detail = (
                        "Waiting for the current memory update to finish"
                    )
                await asyncio.sleep(1)
            if claim.status != "claimed":
                if organization:
                    organization.stage = "failed"
                    organization.detail = "Could not start the memory update"
                    organization.updated_at = time.time()
                return claim.status
            if organization is None:
                organization = wiki.WikiOrganization(id=run_id)
                self._organizations[user_id] = organization
            organization.progress = None
            organization.model_responses = 0
            organization.tool_calls = 0
            organization.started_at = organization.updated_at = time.time()
            token = claim.ownership_token
            diagnostics.update(worker_id=worker_id, job_id=token)
            heartbeat = None
            staging = None
            try:
                diagnostics["stage"] = "memory_workspace"
                if organization:
                    organization.stage = "preparing"
                    organization.detail = "Preparing conversation sources"
                    organization.updated_at = time.time()
                staging = TemporaryDirectory(
                    prefix=".memory-consolidate-", dir=published_root.parent
                )
                root = Path(staging.name) / "memories"
                await _workspace_io(ensure_layout, published_root)
                await _workspace_io(
                    shutil.copytree, published_root, root, symlinks=True
                )
                await _workspace_io(prepare_workspace, root)
                await _workspace_io(migrate_workspace, root)
                metadata = await self.history(user_id).enabled_threads()
                selected = await asyncio.to_thread(
                    store.phase2_inputs,
                    limit=self.config.max_raw_memories_for_consolidation,
                    enabled_threads=metadata,
                )
                organization.detail = (
                    f"Preparing {len(selected)} conversation summaries"
                )
                organization.updated_at = time.time()
                await _workspace_io(
                    sync_summaries, root, selected, enabled_threads=metadata
                )
                controls = wiki.read_control(root)
                previous = {
                    p.id: (p.title, p.summary, p.aliases, p.sources, p.body)
                    for p in wiki.pages(root)
                }
                # Evidence and human instructions are immutable to the generator.
                protected = {
                    p.relative_to(root).as_posix(): p.read_bytes()
                    for directory in ("sessions", "notes", "extensions")
                    for p in (root / directory).rglob("*")
                    if p.is_file() and not p.is_symlink()
                }
                changes, diff = await _workspace_io(workspace_diff, root)
                try:
                    valid = valid_summary((root / "memory_summary.md").read_text())
                except (OSError, UnicodeError):
                    valid = False
                if changes or not valid:
                    with provider_credentials_scope(
                        await load_actor_provider_credentials(user_id)
                    ):
                        diagnostics["stage"] = "memory_generation"
                        if organization:
                            organization.progress = None
                            organization.stage = "organizing"
                            organization.detail = "Generating and updating topics"
                            organization.updated_at = time.time()
                        await _workspace_io(write_workspace_diff, root, changes, diff)
                        client, binding = resolve_provider_client(
                            ModelSlot.MEMORY_CONSOLIDATION,
                            provider_registry=self.providers,
                        )
                        diagnostics.update(
                            provider=binding.provider,
                            model=binding.model,
                            changes=changes,
                            workspace_diff=diff,
                        )
                        model_info = self.providers.resolve(
                            provider=ProviderName(binding.provider),
                            provider_model=binding.model,
                        ).model_info

                        async def renew():
                            while True:
                                if not await asyncio.to_thread(
                                    store.heartbeat_phase2, token
                                ):
                                    raise RuntimeError(
                                        "memory consolidation lease was lost"
                                    )
                                await asyncio.sleep(JOB_HEARTBEAT_SECONDS)

                        heartbeat = asyncio.create_task(renew())
                        prompt = consolidation_prompt(root)
                        for attempt in range(2):
                            worker = asyncio.create_task(
                                consolidate(
                                    root=root,
                                    client=client,
                                    model=binding.model,
                                    prompt=prompt,
                                    parent_policy=self.parent_policy,
                                    model_info=model_info,
                                    organization=organization,
                                )
                            )
                            try:
                                done, _ = await asyncio.wait(
                                    (worker, heartbeat),
                                    return_when=asyncio.FIRST_COMPLETED,
                                )
                                for task in done:
                                    await task
                            finally:
                                worker.cancel()
                                await asyncio.gather(worker, return_exceptions=True)
                            for relative, content in protected.items():
                                path = root / relative
                                if not path.is_file() or path.read_bytes() != content:
                                    raise ValueError(
                                        "memory generator modified source evidence"
                                    )
                            diagnostics["stage"] = "memory_verification"
                            if organization:
                                organization.progress = None
                                organization.stage = "reviewing"
                                organization.detail = (
                                    "Checking topic structure and source references"
                                )
                                organization.updated_at = time.time()
                            await _workspace_io(wiki.enforce_controls, root, controls)
                            await _workspace_io(wiki.rebuild_index, root)
                            await _workspace_io(validate_artifacts, root)
                            try:
                                changed_pages = [
                                    p
                                    for p in wiki.pages(root)
                                    if previous.get(p.id)
                                    != (
                                        p.title,
                                        p.summary,
                                        p.aliases,
                                        p.sources,
                                        p.body,
                                    )
                                ]
                                organization.detail = (
                                    f"Reviewing sources for {len(changed_pages)} "
                                    "updated topics"
                                )
                                organization.updated_at = time.time()
                                await verify_knowledge(
                                    root=root,
                                    pages=changed_pages,
                                    client=client,
                                    model=binding.model,
                                    organization=organization,
                                )
                                break
                            except ValueError as exc:
                                if attempt == 1:
                                    raise
                                if organization:
                                    organization.stage = "organizing"
                                    organization.detail = (
                                        "Revising topics after source review"
                                    )
                                    organization.updated_at = time.time()
                                prompt = consolidation_prompt(root) + (
                                    "\nSource review found these defects in the "
                                    "candidate wiki:\n"
                                    + str(exc)
                                    + "\nFix those pages in place against "
                                    "their original sources. "
                                    "Remove unsupported claims. Retain "
                                    "independently supported "
                                    "knowledge; do not restart the entire wiki."
                                )
                        if not await asyncio.to_thread(store.heartbeat_phase2, token):
                            raise RuntimeError(
                                "memory consolidation lease was lost "
                                "before baseline reset"
                            )
                        await _workspace_io(reset_baseline, root)
                # No await between publishing files and committing the lease.
                # Existing readers keep their path; the summary is published last.
                diagnostics["stage"] = "memory_publication"
                if organization:
                    organization.progress = None
                    organization.stage = "publishing"
                    organization.detail = "Saving reviewed topics"
                    organization.updated_at = time.time()
                watermark = max(
                    [
                        claim.input_watermark,
                        *(row["source_updated_at"] for row in selected),
                    ]
                )
                if not store.finish_phase2(
                    token,
                    watermark,
                    selected,
                    publication=lambda: publish_workspace(published_root, root),
                ):
                    raise RuntimeError(
                        "memory consolidation completion was not committed"
                    )
                if organization:
                    organization.progress = 100
                    organization.stage = "completed"
                    organization.detail = "Memory organized"
                    organization.updated_at = time.time()
                return "succeeded"
            except asyncio.CancelledError:
                store.release_job(PHASE2, "global", token)
                if organization:
                    organization.stage = (
                        "cancelled" if self.is_online(user_id) else "queued"
                    )
                    organization.detail = (
                        "Memory organization stopped"
                        if self.is_online(user_id)
                        else "Waiting for Vestry to be open and online"
                    )
                    organization.updated_at = time.time()
                raise
            except (httpx.TransportError, ConnectionError, TimeoutError):
                store.release_job(PHASE2, "global", token)
                if organization:
                    organization.stage = "queued"
                    organization.detail = "Waiting for the connection to return"
                    organization.updated_at = time.time()
                logger.info(
                    "memory_consolidation_waiting_for_connection", user_id=user_id
                )
                return "pending"
            except Exception as exc:
                logger.exception(
                    "memory_consolidation_failed",
                    **diagnostics,
                    diagnostics=diagnostics,
                )
                await asyncio.to_thread(store.fail_phase2, token, str(exc))
                if organization:
                    organization.stage = "failed"
                    organization.detail = "The memory update could not finish"
                    organization.updated_at = time.time()
                return "failed"
            finally:
                if heartbeat:
                    heartbeat.cancel()
                    await asyncio.gather(heartbeat, return_exceptions=True)
                if staging is not None:
                    staging.cleanup()

    async def edit_page(
        self,
        user_id: str,
        request: wiki.WikiWrite | None,
        *,
        page_id: str | None = None,
        preferences: wiki.WikiPreferences | None = None,
        restore: wiki.WikiRestore | None = None,
    ):
        """Human edits share the background worker's durable publication lease."""
        store, published = self.store(user_id), self.files(user_id).root
        while True:
            claim = store.claim_phase2(f"{os.getpid()}:{uuid4()}", user_requested=True)
            if claim.status == "claimed":
                break
            if claim.status != "skipped_running":
                raise RuntimeError("memory workspace is unavailable")
            await asyncio.sleep(1)
        try:
            ensure_layout(published)
            with TemporaryDirectory(
                prefix=".memory-edit-", dir=published.parent
            ) as temporary:
                root = Path(temporary) / "memories"
                await _workspace_io(shutil.copytree, published, root, symlinks=True)
                if preferences is not None:
                    control = wiki.read_control(root)
                    control["preferences"] = preferences.model_dump()
                    wiki.write_control(root, control)
                    wiki.rebuild_index(root)
                    result = preferences
                elif restore is not None:
                    result = await _workspace_io(wiki.restore_page, root, restore)
                elif request is None:
                    result = await _workspace_io(wiki.delete_page, root, page_id)
                else:
                    result = await _workspace_io(wiki.save_page, root, request, page_id)
                await _workspace_io(validate_artifacts, root)
                await _workspace_io(reset_baseline, root)
                if not store.finish_phase2(
                    claim.ownership_token,
                    claim.input_watermark,
                    None,
                    publication=lambda: publish_workspace(published, root),
                ):
                    raise RuntimeError("memory publication lease was lost")
                return result
        except BaseException:
            store.fail_phase2(claim.ownership_token, "knowledge edit did not publish")
            raise

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
