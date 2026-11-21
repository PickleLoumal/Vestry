"""Maintained knowledge wiki on the existing actor-scoped memory lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from uuid import uuid4

import httpx
import sentry_sdk

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseCompleted,
)
from vestry.infrastructure.clients.responses_types import (
    response_terminal_disposition as _response_terminal_disposition,
)
from vestry.infrastructure.sentry_telemetry import (
    diagnostic_user_scope,
    resolve_diagnostic_user,
    runtime_trace_id,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.runtime.loop_state import LOOP_STATE_SCHEMA_VERSION
from vestry.runtime.model_routing.catalog import ModelSlot
from vestry.runtime.model_routing.clients import resolve_provider_client
from vestry.runtime.online_session import OnlineSessionRequired
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)
from vestry.runtime.providers.contracts import ProviderName

from . import wiki
from .config import (
    JOB_HEARTBEAT_SECONDS,
    ROLLOUT_SUMMARY_MAX_BYTES,
    MemoryConfig,
)
from .contracts import (
    EXTRACTION_OUTPUT_SCHEMA,
    ExtractionOutput,
    ListArguments,
    ReadArguments,
    SearchArguments,
)
from .history import MemoryHistory
from .local import LocalMemories
from .prompts import consolidation_prompt, extraction_input, read_context, render
from .publication import (
    PublicationConflict,
    checkout,
    mark_sources,
    materialize,
    progress,
    publish,
    published_revision_changes,
    snapshot,
    tree,
)
from .recovery import MemoryClient, restore_workspace, save_workspace
from .rollout import redact_secrets, serialize_tiered_input, token_limit
from .store import PHASE2, STAGE1, MemoryBudgetExceeded, MemoryStore
from .text import truncate_text
from .verification import verify_knowledge
from .workspace import (
    clear_workspace,
    ensure_layout,
    migrate_workspace,
    sync_summaries,
    valid_summary,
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


def _report_pending_sources(
    organization: wiki.WikiOrganization | None, pending: list[str]
) -> bool:
    if not pending or organization is None or organization.stage != "completed":
        return False
    organization.stage = "failed"
    organization.progress = None
    unit = "conversation" if len(pending) == 1 else "conversations"
    organization.detail = (
        f"Processed available conversations; {len(pending)} {unit} pending"
    )
    organization.updated_at = time.time()
    return True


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

    async def set_online(self, user_id: str, online: bool) -> None:
        if online:
            self.store(user_id).recover_abandoned_jobs()
            self.start(user_id, "memory-maintenance")
            return
        # Presence controls automatic maintenance. Explicit organization belongs
        # to its request, not to the independent updates socket.
        task = self._tasks.get((user_id, "maintenance"))
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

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
        return LocalMemories(snapshot(self.home(user_id) / "memories"))

    async def query(
        self, user_id: str, arguments: ListArguments | ReadArguments | SearchArguments
    ) -> dict:
        operation = (
            "list"
            if isinstance(arguments, ListArguments)
            else "read"
            if isinstance(arguments, ReadArguments)
            else "search"
        )
        files = await _workspace_io(self.files, user_id)
        result = await _workspace_io(getattr(files, operation), arguments)
        rows = result.get("entries", result.get("matches", []))
        sources = rows if operation == "list" else [result, *rows]
        ids = {
            path.removeprefix("sessions/").removesuffix(".jsonl")
            for row in sources
            if isinstance(path := row.get("path"), str)
            and path.startswith("sessions/")
            and path.endswith(".jsonl")
        }
        if ids and self.runtime is not None:
            titles = await self.runtime.get_session_titles_for_ids(
                sorted(ids), user_id=user_id
            )
            for row in sources:
                path = row.get("path")
                if isinstance(path, str) and path.startswith("sessions/"):
                    row["title"] = titles.get(
                        path.removeprefix("sessions/").removesuffix(".jsonl")
                    )
        return result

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

    def language_context(self, user_id: str) -> list[dict[str, str]]:
        """Read language-related knowledge without Chat's tool-reading protocol."""
        root = self.files(user_id).root
        if not self.config.use_memories or not wiki.preferences(root).use_in_answers:
            return []
        pages = wiki.pages(root)
        language_pages = [
            {"title": page.title, "text": page.body}
            for page in pages
            if re.search(
                r"\blanguages?\b|语言|語言",
                "\n".join((page.title, page.summary, *page.aliases)),
                re.IGNORECASE,
            )
        ]
        # Existing page summaries preserve Memory's writing language even when
        # the user has no dedicated language-preference page.
        return language_pages or [
            {"title": page.title, "text": page.summary} for page in pages
        ]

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
        tasks = [task for (owner, _), task in self._tasks.items() if owner == user_id]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.to_thread(self.store(user_id).clear)
        await _workspace_io(clear_workspace, self.home(user_id) / "memories")
        await _workspace_io(clear_workspace, self.home(user_id) / ".memory-views")
        for staging in self.home(user_id).glob(".memory-consolidate-*"):
            await _workspace_io(shutil.rmtree, staging)
        self._organizations.pop(user_id, None)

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
            or (user_id, "knowledge-organization") in self._tasks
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
            try:
                if not self.is_online(user_id):
                    return
                await asyncio.to_thread(ensure_layout, root)
                # Durable knowledge is not forgotten merely because it was unused.
                # Native quota check applies only to Codex-auth rate limits. Vestry's
                # configured providers supply no such quota snapshot:
                # native None=>allow.
                candidates = await history.enabled_threads(
                    current_thread=thread_id, candidates=self.config
                )
                pending = await self.extract_changes(
                    user_id, candidates, limit=self.config.max_rollouts_per_startup
                )
                if self.is_online(user_id) and any(
                    job["kind"] == PHASE2
                    and job["status"] not in {"done", "budget_exhausted"}
                    for job in store.status()["jobs"]
                ):
                    await self.consolidate(user_id, thread_id)
                    organization = self.organization(user_id)
                    if (
                        _report_pending_sources(organization, pending)
                        and organization.started_at is not None
                    ):
                        await asyncio.to_thread(
                            store.record_organization, organization.model_dump()
                        )
            except asyncio.CancelledError:
                raise
            except Exception:
                # Upstream background generation failure does not
                # cancel foreground chat.
                logger.exception(
                    "memory_startup_failed",
                    user_id=user_id,
                    thread_id=thread_id,
                    stage="memory_startup",
                )

    async def extract_changes(
        self,
        user_id: str,
        candidates: dict[str, dict],
        *,
        limit: int | None = None,
        organization: wiki.WikiOrganization | None = None,
    ) -> list[str]:
        store = self.store(user_id)
        concurrency = 4 if organization else self.config.max_rollouts_per_startup
        semaphore = asyncio.Semaphore(concurrency)
        pending, claimed = [], []
        checked = 0

        async def extract(row):
            nonlocal checked
            async with semaphore:
                if limit is not None and len(claimed) >= limit:
                    return
                for attempt in range(2 if organization else 1):
                    claim = store.claim_stage1(
                        row["thread_id"],
                        f"{os.getpid()}:{organization.id if organization else uuid4()}",
                        row["source_updated_at"],
                        max_running_jobs=concurrency,
                        user_requested=organization is not None,
                    )
                    if claim.status == "claimed":
                        claimed.append((row["thread_id"], claim.ownership_token))
                        await self._extract(
                            user_id,
                            row,
                            claim.ownership_token,
                            organization=organization,
                        )
                        job = next(
                            job
                            for job in store.status()["jobs"]
                            if job["kind"] == STAGE1
                            and job["job_key"] == row["thread_id"]
                        )
                        if organization and attempt == 0 and job["status"] == "error":
                            continue
                        if job["status"] != "done":
                            pending.append(job["status"])
                    elif claim.status != "skipped_up_to_date":
                        pending.append(claim.status)
                    break
                checked += 1
                if organization:
                    organization.detail = (
                        f"Checked {checked} of {len(candidates)} conversations"
                    )
                    organization.updated_at = time.time()

        try:
            async with asyncio.TaskGroup() as tasks:
                for row in candidates.values():
                    tasks.create_task(extract(row))
        finally:
            for thread_id, token in claimed:
                store.release_job(STAGE1, thread_id, token)
        return pending

    async def _extract(
        self,
        user_id: str,
        row: dict,
        token: str,
        *,
        organization: wiki.WikiOrganization | None = None,
    ) -> None:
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
            ledger_owner_scope(user_id),
            ai_usage_scope(
                user_id=user_id,
                scenario="memory_generation",
                run_id=diagnostics["run_id"],
                session_id=thread_id,
            ),
            set_runtime_identity(
                user_id=user_id, session_id=thread_id, run_id=diagnostics["run_id"]
            ),
            diagnostic_user_scope(
                await resolve_diagnostic_user(user_id, refresh=True)
            ) as scope,
            sentry_sdk.start_transaction(
                name="Memory extraction",
                op="background.memory",
                trace_id=runtime_trace_id(diagnostics["run_id"]),
            ),
        ):
            scope.set_tag("run_id", diagnostics["run_id"])
            scope.set_tag("thread_id", thread_id)
            result, completion = "", None
            try:
                items = await self.history(user_id).export(thread_id)
                if not items:
                    await asyncio.to_thread(
                        store.finish_stage1,
                        thread_id,
                        token,
                        row["source_updated_at"],
                        summary="",
                        slug="",
                    )
                    return
                with provider_credentials_scope(
                    await load_actor_provider_credentials(user_id)
                ):
                    client, binding = resolve_provider_client(
                        ModelSlot.MEMORY_EXTRACTION,
                        provider_registry=self.providers,
                        output_token_limit=self.config.max_request_output_tokens,
                    )
                    client = MemoryClient(
                        client,
                        store=store,
                        kind=STAGE1,
                        key=thread_id,
                        token=token,
                        config=self.config,
                        provider=binding.provider,
                    )
                    diagnostics.update(provider=binding.provider, model=binding.model)
                    resolved = self.providers.resolve(
                        provider=ProviderName(binding.provider),
                        provider_model=binding.model,
                    )
                    info = resolved.model_info
                    budget = token_limit(
                        info.effective_context_window(
                            reserved_output_tokens=self.config.max_request_output_tokens
                        )
                        if info
                        else None,
                    )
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
                            if organization:
                                organization.model_responses += 1
                                organization.updated_at = time.time()
                            completion = event
                            break
                    if (
                        completion is None
                        or _response_terminal_disposition(completion) != "completed"
                    ):
                        raise RuntimeError("memory extraction did not complete")
                    output = ExtractionOutput.model_validate_json(result)
                    if organization and output.commentary.strip():
                        organization.commentary = redact_secrets(
                            output.commentary.strip()
                        )
                        organization.updated_at = time.time()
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
            except (
                httpx.TransportError,
                ConnectionError,
                TimeoutError,
                OnlineSessionRequired,
            ) as exc:
                store.release_job(STAGE1, thread_id, token)
                logger.info(
                    "memory_extraction_waiting_for_session"
                    if isinstance(exc, OnlineSessionRequired)
                    else "memory_extraction_waiting_for_connection",
                    user_id=user_id,
                    thread_id=thread_id,
                )
            except Exception as exc:
                diagnostics.update(
                    assembled_response=result,
                    response_bytes=len(result.encode()),
                    completion=asdict(completion) if completion else None,
                )
                if isinstance(exc, MemoryBudgetExceeded):
                    logger.info(
                        "memory_extraction_budget_exhausted",
                        thread_id=thread_id,
                        user_id=user_id,
                        dimension=exc.dimension,
                        used=exc.used,
                        limit=exc.limit,
                    )
                    await asyncio.to_thread(
                        store.exhaust_job, STAGE1, thread_id, token, str(exc)
                    )
                else:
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
                    await asyncio.to_thread(
                        store.fail_stage1, thread_id, token, str(exc)
                    )

    def organization(self, user_id: str) -> wiki.WikiOrganization | None:
        return self._organizations.get(user_id)

    def start_organization(self, user_id: str) -> asyncio.Task[wiki.WikiOrganization]:
        """Own one explicit organization task shared by chat and settings."""
        key = (user_id, "knowledge-organization")
        if key in self._tasks and not self._tasks[key].done():
            return self._tasks[key]
        background = self._tasks.get((user_id, "maintenance"))
        if background is not None and not background.done():
            background.cancel()
        organization = wiki.WikiOrganization(id=str(uuid4()))
        self.store(user_id).enqueue_consolidation()
        self._organizations[user_id] = organization
        organization.detail = "Waiting to start"
        organization.updated_at = time.time()
        task = asyncio.create_task(
            self._organize(user_id, organization), name=f"memory-organization-{user_id}"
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
                organization.stage = "cancelled"
                organization.detail = "Memory organization stopped"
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
        return task

    async def _organize(
        self, user_id: str, organization: wiki.WikiOrganization
    ) -> wiki.WikiOrganization:
        """Manual organization includes unextracted conversation changes."""
        organization.stage = "preparing"
        organization.detail = "Reading new conversation details"
        organization.started_at = organization.updated_at = time.time()
        background = self._tasks.get((user_id, "maintenance"))
        if background is not None:
            await asyncio.gather(background, return_exceptions=True)
        with ledger_owner_scope(user_id):
            history = self.history(user_id)
            candidates = await history.enabled_threads()
            pending = await self.extract_changes(
                user_id, candidates, organization=organization
            )
            while True:
                result = await self.consolidate(
                    user_id, user_requested=True, organization=organization
                )
                if result != "pending":
                    break
            if _report_pending_sources(organization, pending):
                await asyncio.to_thread(
                    self.store(user_id).record_organization,
                    organization.model_dump(),
                )
            return organization

    async def consolidate(
        self,
        user_id: str,
        worker_id: str | None = None,
        *,
        user_requested: bool = False,
        organization: wiki.WikiOrganization | None = None,
    ) -> str:
        from .worker import consolidate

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
            diagnostic_user_scope(
                await resolve_diagnostic_user(user_id, refresh=True)
            ) as scope,
            sentry_sdk.start_transaction(
                name="Memory consolidation",
                op="background.memory",
                trace_id=runtime_trace_id(run_id),
            ),
        ):
            scope.set_tag("run_id", run_id)
            store, published_root = self.store(user_id), self.home(user_id) / "memories"
            published_view = await _workspace_io(snapshot, published_root)
            await asyncio.to_thread(
                store.acknowledge_sources, progress(published_view)["sources"]
            )
            previous_failure = next(
                (
                    job["last_error"]
                    for job in store.status()["jobs"]
                    if job["kind"] == PHASE2
                ),
                None,
            )
            while True:
                # Adopt the claimed lease before the next cancellation boundary.
                claim = store.claim_phase2(
                    f"{os.getpid()}:{worker_id}", user_requested=user_requested
                )
                if not user_requested or claim.status != "skipped_running":
                    break
                # Coalesce background updates; foreground edits publish independently.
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
            organization.updated_at = time.time()
            if organization.started_at is None:
                organization.started_at = organization.updated_at
            await asyncio.to_thread(
                store.record_organization, organization.model_dump()
            )
            token = claim.ownership_token
            diagnostics.update(worker_id=worker_id, job_id=token)
            heartbeat = None
            staging = None
            previous_workspace = None
            changed_pages: list[wiki.WikiPage] = []
            try:
                diagnostics["stage"] = "memory_workspace"
                if organization:
                    organization.stage = "preparing"
                    organization.detail = "Preparing conversation sources"
                    organization.updated_at = time.time()
                staging = Path(
                    mkdtemp(prefix=".memory-consolidate-", dir=published_root.parent)
                )
                root = staging / "memories"
                base = await _workspace_io(checkout, published_root, root)
                await _workspace_io(migrate_workspace, root)
                metadata = await self.history(user_id).enabled_threads()
                withdrawn = await asyncio.to_thread(store.withdrawn_threads)
                metadata = {
                    key: row for key, row in metadata.items() if key not in withdrawn
                }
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
                # Coding commands use one ordinary filesystem. Source withdrawal
                # above remains authoritative; materialize never restores it.
                for directory in ("knowledge", "notes", "sessions"):
                    await _workspace_io(materialize, root, directory)
                controls = wiki.read_control(root)
                previous = {
                    p.id: (p.title, p.summary, p.aliases, p.sources, p.body)
                    for p in wiki.pages(root)
                }
                page_bases: dict[str, str] = {}
                # Compare immutable Git objects, including sources loaded later.
                protected = {
                    name: oid
                    for name, oid in (await _workspace_io(tree, root)).items()
                    if not name.startswith("knowledge/")
                    and name not in {"memory_summary.md", wiki.CONTROL}
                }
                changes, diff = await _workspace_io(workspace_diff, root)
                migration_needed = progress(root)["content_version"] < 1 and bool(
                    previous
                )
                try:
                    valid = valid_summary((root / "memory_summary.md").read_text())
                except (OSError, UnicodeError):
                    valid = False
                if not valid:
                    await _workspace_io(wiki.rebuild_index, root)
                if changes or migration_needed:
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
                            output_token_limit=self.config.max_request_output_tokens,
                        )
                        client = MemoryClient(
                            client,
                            store=store,
                            kind=PHASE2,
                            key="global",
                            token=token,
                            config=self.config,
                            provider=binding.provider,
                        )
                        signature = hashlib.sha256(
                            json.dumps(
                                {
                                    "sources": protected,
                                    "selected": [
                                        (row["thread_id"], row["source_updated_at"])
                                        for row in selected
                                    ],
                                    "enabled": metadata,
                                    "controls": controls,
                                    "model": [binding.provider, binding.model],
                                    "protocol": consolidation_prompt(
                                        Path("MEMORY_ROOT")
                                    ),
                                    "schema": [1, LOOP_STATE_SCHEMA_VERSION],
                                },
                                sort_keys=True,
                                default=str,
                            ).encode()
                        ).hexdigest()
                        saved = (store.job(PHASE2, "global") or {}).get("checkpoint")
                        recovery = json.loads(saved) if saved else None
                        previous_workspace = (
                            recovery.get("workspace") if recovery else None
                        )
                        if recovery and recovery["signature"] == signature:
                            await _workspace_io(shutil.rmtree, root)
                            await _workspace_io(
                                restore_workspace, published_root.parent, root, recovery
                            )
                            base = recovery["base"]
                        else:
                            recovery = {
                                "signature": signature,
                                "base": base,
                                "phase": "generating",
                                "attempt": 0,
                            }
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
                        if previous_failure:
                            prompt += (
                                "\nThe previous update did not finish. Recheck these "
                                "reported defects against the current original "
                                "sources and repair only affected topics:\n"
                                + previous_failure
                            )
                        if migration_needed:
                            prompt += "\n" + render("migration.md")
                        if recovery.get("prompt"):
                            prompt = recovery["prompt"].replace(
                                recovery.get("root", str(root)), str(root)
                            )
                        if previous_failure and previous_failure not in prompt:
                            prompt += (
                                "\nPrevious attempt did not finish:\n"
                                + previous_failure
                            )
                        recovery["prompt"] = prompt

                        async def checkpoint(frontier=None):
                            if frontier is not None:
                                recovery["frontier"] = {
                                    "input": frontier.next_input,
                                    "compacted": frontier.compacted,
                                    "loop_state": frontier.loop_state.to_payload(),
                                }
                            recovery["root"] = str(root)
                            await _workspace_io(
                                save_workspace, root, store, token, recovery
                            )

                        resume = recovery.get("frontier")
                        if resume:
                            resume = json.loads(
                                json.dumps(resume).replace(
                                    json.dumps(recovery.get("root", str(root)))[1:-1],
                                    json.dumps(str(root))[1:-1],
                                )
                            )
                            recovery["frontier"] = resume
                        for attempt in range(recovery["attempt"], 2):
                            recovery["attempt"] = attempt
                            if recovery["phase"] != "reviewing":
                                await checkpoint()
                                worker = asyncio.create_task(
                                    consolidate(
                                        root=root,
                                        client=client,
                                        model=binding.model,
                                        prompt=prompt,
                                        parent_policy=self.parent_policy,
                                        model_info=model_info,
                                        max_output_tokens=self.config.max_request_output_tokens,
                                        organization=organization,
                                        resume=resume,
                                        checkpoint=checkpoint,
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
                                recovery["phase"] = "reviewing"
                                recovery.pop("frontier", None)
                                await checkpoint()
                            after = await _workspace_io(tree, root)
                            changed_evidence = {
                                name: oid
                                for name, oid in after.items()
                                if not name.startswith("knowledge/")
                                and name not in {"memory_summary.md", wiki.CONTROL}
                            }
                            protected_changes = [
                                {
                                    "path": name,
                                    "before": protected.get(name),
                                    "after": changed_evidence.get(name),
                                }
                                for name in sorted(
                                    set(protected) | set(changed_evidence)
                                )
                                if protected.get(name) != changed_evidence.get(name)
                            ]
                            controls_changed = wiki.read_control(root) != controls
                            if protected_changes or controls_changed:
                                diagnostics.update(
                                    protected_changes=protected_changes,
                                    controls_changed=controls_changed,
                                )
                                store.save_checkpoint(token, None)
                                raise ValueError(
                                    "memory generator modified source evidence or "
                                    "controls"
                                )
                            diagnostics["stage"] = "memory_verification"
                            if organization:
                                organization.progress = None
                                organization.stage = "reviewing"
                                organization.detail = (
                                    "Checking topic structure and source references"
                                )
                                organization.updated_at = time.time()
                            try:
                                await _workspace_io(
                                    wiki.enforce_controls, root, controls
                                )
                                organization.failed_topics = {}
                                drafts = await _workspace_io(
                                    wiki.pages, root, errors=organization.failed_topics
                                )
                                changed_pages = [
                                    p
                                    for p in drafts
                                    if previous.get(p.id)
                                    != (
                                        p.title,
                                        p.summary,
                                        p.aliases,
                                        p.sources,
                                        p.body,
                                    )
                                ]
                                reviewers = asyncio.Semaphore(3)

                                async def review_page(page, reviewers=reviewers):
                                    async with reviewers:
                                        organization.stage = "reviewing"
                                        organization.detail = f"Reviewing {page.title}"
                                        organization.updated_at = time.time()
                                        try:
                                            await _workspace_io(
                                                wiki.validate_wiki, root, {page.id}
                                            )
                                            await verify_knowledge(
                                                root=root,
                                                pages=[page],
                                                client=client,
                                                model=binding.model,
                                                organization=organization,
                                            )
                                        except Exception as exc:
                                            return page, str(exc)
                                        return page, None

                                reviews = [
                                    asyncio.create_task(review_page(page))
                                    for page in changed_pages
                                ]
                                try:
                                    for reviewed in asyncio.as_completed(reviews):
                                        page, failure = await reviewed
                                        if failure is not None:
                                            organization.failed_topics[page.id] = (
                                                failure
                                            )
                                            continue
                                        organization.stage = "publishing"
                                        organization.detail = f"Saving {page.title}"
                                        if not store.heartbeat_phase2(token):
                                            raise RuntimeError(
                                                "memory consolidation lease was lost "
                                                "before topic publication"
                                            )
                                        try:
                                            page_bases[page.id] = await _workspace_io(
                                                publish,
                                                published_root,
                                                root,
                                                page_bases.get(page.id, base),
                                                organization_id=run_id,
                                                paths={
                                                    f"knowledge/{page.id}.md",
                                                    *(
                                                        source.path
                                                        for source in page.sources
                                                    ),
                                                },
                                            )
                                        except ValueError as exc:
                                            organization.failed_topics[page.id] = str(
                                                exc
                                            )
                                            continue
                                        previous[page.id] = (
                                            page.title,
                                            page.summary,
                                            page.aliases,
                                            page.sources,
                                            page.body,
                                        )
                                        if (
                                            page.title
                                            not in organization.updated_topics
                                        ):
                                            organization.updated_topics.append(
                                                page.title
                                            )
                                        organization.stage = "reviewing"
                                        organization.detail = (
                                            "Reviewing remaining topics"
                                        )
                                finally:
                                    for review in reviews:
                                        review.cancel()
                                    await asyncio.gather(
                                        *reviews, return_exceptions=True
                                    )
                                if organization.failed_topics:
                                    failures = organization.failed_topics.items()
                                    raise ValueError(
                                        "; ".join(
                                            f"{key}: {error}" for key, error in failures
                                        )
                                    )
                                break
                            except ValueError as exc:
                                if attempt == 1:
                                    recovery.update(
                                        phase="generating",
                                        attempt=0,
                                        prompt=consolidation_prompt(root)
                                        + "\nRepair only these source-review defects:\n"
                                        + str(exc),
                                    )
                                    await checkpoint()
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
                                recovery.update(
                                    phase="generating",
                                    attempt=attempt + 1,
                                    prompt=prompt,
                                )
                                resume = None
                                await checkpoint()
                        if not await asyncio.to_thread(store.heartbeat_phase2, token):
                            raise RuntimeError(
                                "memory consolidation lease was lost before publication"
                            )

                # The Git commit and source manifest publish together. SQLite is an
                # acknowledgement; recovery never needs to call the model again.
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
                mark_sources(root, selected, metadata, content_version=1)
                if not store.heartbeat_phase2(token):
                    raise RuntimeError(
                        "memory consolidation lease was lost before publication"
                    )
                # Pages already accepted above remain published even when a later
                # page fails. Finish source bookkeeping and removals separately.
                final_paths = {
                    path
                    for path in (set(protected) | set(await _workspace_io(tree, root)))
                    if not path.startswith("knowledge/")
                } | {
                    f"knowledge/{page_id}.md"
                    for page_id in previous
                    if not (root / f"knowledge/{page_id}.md").exists()
                }
                await _workspace_io(
                    publish,
                    published_root,
                    root,
                    base,
                    paths=final_paths,
                    organization_id=run_id,
                )
                store.save_checkpoint(token, None)
                if not store.finish_phase2(token, watermark, selected):
                    raise RuntimeError(
                        "memory consolidation completion was not committed"
                    )
                if store.phase2_inputs(limit=1, enabled_threads=metadata):
                    store.enqueue_consolidation()
                if organization:
                    organization.progress = 100
                    organization.stage = "completed"
                    organization.detail = (
                        (
                            "No lasting details found in eligible conversations"
                            if organization.model_responses
                            else "No new conversation details to organize"
                        )
                        if not wiki.pages(self.files(user_id).root)
                        else "Memory organized"
                        if organization.model_responses
                        else "Memory is already up to date"
                    )
                    organization.updated_at = time.time()
                return "succeeded"
            except PublicationConflict:
                # The draft's base is no longer publishable. Rebuild against the
                # current revision without refunding the logical job's budget.
                store.save_checkpoint(token, None)
                store.release_job(PHASE2, "global", token)
                organization.stage = "preparing" if user_requested else "queued"
                organization.detail = "Reading updated topics before retrying"
                organization.updated_at = time.time()
                return "pending"
            except asyncio.CancelledError:
                store.release_job(PHASE2, "global", token)
                if organization:
                    organization.stage = (
                        "cancelled"
                        if user_requested or self.is_online(user_id)
                        else "queued"
                    )
                    organization.detail = (
                        "Memory organization stopped"
                        if organization.stage == "cancelled"
                        else "Waiting for Vestry to be open and online"
                    )
                    organization.updated_at = time.time()
                raise
            except (
                httpx.TransportError,
                ConnectionError,
                TimeoutError,
                OnlineSessionRequired,
            ) as exc:
                if user_requested:
                    store.fail_phase2(token, str(exc))
                else:
                    store.release_job(PHASE2, "global", token)
                if organization:
                    organization.stage = "failed" if user_requested else "queued"
                    organization.detail = (
                        "Memory update needs an active signed-in connection"
                        if isinstance(exc, OnlineSessionRequired)
                        else "Memory update stopped because the connection failed"
                    )
                    organization.updated_at = time.time()
                logger.info(
                    "memory_consolidation_connection_unavailable",
                    user_id=user_id,
                    user_requested=user_requested,
                    status="failed" if user_requested else "pending",
                    requires_sign_in=isinstance(exc, OnlineSessionRequired),
                )
                return "failed" if user_requested else "pending"
            except Exception as exc:
                if isinstance(exc, MemoryBudgetExceeded):
                    logger.info(
                        "memory_consolidation_budget_exhausted",
                        **diagnostics,
                        dimension=exc.dimension,
                        used=exc.used,
                        limit=exc.limit,
                    )
                    await asyncio.to_thread(
                        store.exhaust_job, PHASE2, "global", token, str(exc)
                    )
                else:
                    logger.exception(
                        "memory_consolidation_failed",
                        **diagnostics,
                        diagnostics=diagnostics,
                    )
                    await asyncio.to_thread(store.fail_phase2, token, str(exc))
                if organization:
                    organization.stage = "failed"
                    organization.commentary = None
                    for page in changed_pages:
                        if previous.get(page.id) != (
                            page.title,
                            page.summary,
                            page.aliases,
                            page.sources,
                            page.body,
                        ):
                            organization.failed_topics.setdefault(
                                page.id, "Source review did not finish"
                            )
                    updated = len(organization.updated_topics)
                    failed = len(organization.failed_topics)
                    organization.detail = (
                        f"Updated {updated} {'topic' if updated == 1 else 'topics'}; "
                        f"{failed} still {'needs' if failed == 1 else 'need'} review"
                        if updated and failed
                        else "The memory update could not finish"
                    )
                    if isinstance(exc, MemoryBudgetExceeded):
                        organization.detail = (
                            "Memory update reached its background budget. "
                            "Start another update to continue."
                        )
                    organization.updated_at = time.time()
                return "failed"
            finally:
                await asyncio.to_thread(
                    store.record_organization, organization.model_dump()
                )
                if heartbeat:
                    heartbeat.cancel()
                    await asyncio.gather(heartbeat, return_exceptions=True)
                if staging is not None:
                    # Only the latest durable frontier is retained. Failed/partial
                    # tool writes never become the next worker's input.
                    saved = (store.job(PHASE2, "global") or {}).get("checkpoint")
                    keep = json.loads(saved)["workspace"] if saved else None
                    if staging.name != keep:
                        await _workspace_io(shutil.rmtree, staging)
                    if (
                        previous_workspace
                        and previous_workspace != keep
                        and Path(previous_workspace).name == previous_workspace
                        and previous_workspace.startswith(".memory-consolidate-")
                    ):
                        await _workspace_io(
                            shutil.rmtree,
                            published_root.parent / previous_workspace,
                            ignore_errors=True,
                        )

    async def edit_page(
        self,
        user_id: str,
        request: wiki.WikiWrite | None,
        *,
        page_id: str | None = None,
        preferences: wiki.WikiPreferences | None = None,
        restore: wiki.WikiRestore | None = None,
    ):
        """Explicit human edits do not acquire the background generation lease."""
        published = self.home(user_id) / "memories"
        published.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(
            prefix=".memory-edit-", dir=self.home(user_id)
        ) as temporary:
            root = Path(temporary) / "memories"
            base = await _workspace_io(checkout, published, root)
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
            try:
                commit = await _workspace_io(publish, published, root, base)
                if preferences is None and restore is None:
                    # Saves append original evidence and deletes change the control
                    # record: both publish a revision. Pin that revision now so a
                    # later edit cannot replace this activity's before/after pair.
                    changes = await _workspace_io(
                        published_revision_changes, published, commit
                    )
                    if request is not None:
                        return wiki.WikiPageEdit(
                            **result.model_dump(),
                            changes=changes,
                            citation=wiki.page_source(root, result.id),
                        )
                    return wiki.WikiDeletedEdit(**result.model_dump(), changes=changes)
                return result
            except PublicationConflict as exc:
                raise wiki.WikiConflict(str(exc)) from exc

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
