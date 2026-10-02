"""Codex Memory V2 lifecycle, scoped to the authenticated Vestry actor."""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from uuid import uuid4

from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta, ResponseAssistantMessageDone, ResponseCompleted,
)
from vestry.runtime.loop.model_loop import _response_terminal_disposition
from vestry.logging import get_logger
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.runtime.model_routing.catalog import ModelSlot
from vestry.runtime.model_routing.clients import resolve_provider_client
from vestry.runtime.providers.contracts import ProviderName

from .config import (
    CONCURRENCY_LIMIT, JOB_HEARTBEAT_SECONDS, ROLLOUT_SUMMARY_MAX_BYTES, MemoryConfig,
)
from .contracts import EXTRACTION_OUTPUT_SCHEMA, ExtractionOutput, NoteArguments
from .history import MemoryHistory
from .local import LocalMemories
from .prompts import consolidation_prompt, extraction_input, read_context, render
from .rollout import redact_secrets, serialize_tiered_input, token_limit
from .store import MemoryStore
from .text import truncate_text
from .worker import consolidate
from .workspace import (
    ensure_layout, prepare_workspace, prune_extension_resources, reset_baseline,
    seed_extension_instructions, sync_summaries, valid_summary, validate_artifacts,
    workspace_diff, write_workspace_diff, remove_symlinks, clear_workspace,
)

logger = get_logger(__name__)


class Memories:
    def __init__(self, *, root: Path, runtime, control, providers,
                 config: MemoryConfig, parent_policy: str = "managed") -> None:
        self.root, self.runtime, self.control = root, runtime, control
        self.providers, self.config, self.parent_policy = providers, config, parent_policy
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._started: set[tuple[str, str]] = set()

    def home(self, user_id: str) -> Path:
        if not user_id:
            raise ValueError("memory requires an authenticated actor")
        return self.root / hashlib.sha256(user_id.encode()).hexdigest()

    def files(self, user_id: str) -> LocalMemories:
        return LocalMemories(self.home(user_id) / "memories")

    def store(self, user_id: str) -> MemoryStore:
        return MemoryStore(self.home(user_id) / "memories.sqlite")

    def history(self, user_id: str) -> MemoryHistory:
        return MemoryHistory(runtime=self.runtime, control=self.control,
                             user_id=user_id, home=self.home(user_id))

    def context(self, user_id: str) -> list[dict]:
        return read_context(self.files(user_id).root) if self.config.use_memories else []

    async def readiness(self, user_id: str, minimum: int = 20) -> dict:
        if not 1 <= minimum <= 4096:
            raise ValueError("minConsolidatedThreads must be between 1 and 4096")
        count = await asyncio.to_thread(self.store(user_id).max_consolidated_threads)
        try:
            summary = await asyncio.to_thread((self.files(user_id).root / "memory_summary.md").read_text)
        except (OSError, UnicodeError):
            summary = ""
        return {"v2_consolidated_threads": count, "v2_ready": count >= minimum and valid_summary(summary)}

    async def mark_external_context(self, user_id: str, thread_id: str) -> None:
        if self.config.disable_on_external_context:
            await self.history(user_id).set_mode(thread_id, "polluted")
            await asyncio.to_thread(self.store(user_id).enqueue_forgetting_if_selected, thread_id)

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
            await asyncio.to_thread(self.store(user_id).record_usage, citation.thread_ids())
        except Exception:
            logger.warning("memory_usage_record_failed", exc_info=True)

    def start(self, user_id: str, thread_id: str, *, ephemeral: bool = False,
              is_root: bool = True) -> None:
        key = (user_id, thread_id)
        if ephemeral or not is_root or not self.config.generate_memories or key in self._started:
            return
        self._started.add(key)
        task = asyncio.create_task(self.run_startup(user_id, thread_id), name=f"memories-{thread_id}")
        self._tasks[key] = task
        task.add_done_callback(lambda _: self._tasks.pop(key, None))

    async def run_startup(self, user_id: str, thread_id: str) -> None:
        with ledger_owner_scope(user_id), ai_usage_scope(user_id=user_id, scenario="memory_generation", run_id=str(uuid4()), session_id=thread_id):
            root, store, history = self.files(user_id).root, self.store(user_id), self.history(user_id)
            try:
                await asyncio.to_thread(ensure_layout, root)
                await asyncio.to_thread(seed_extension_instructions, root)
                await asyncio.to_thread(store.prune, self.config.max_unused_days)
                # Native quota check applies only to Codex-auth rate limits. Vestry's
                # configured providers supply no such quota snapshot: native None=>allow.
                candidates = await history.enabled_threads(current_thread=thread_id, candidates=self.config)
                claimed = []
                for row in candidates.values():
                    if len(claimed) >= self.config.max_rollouts_per_startup:
                        break
                    claim = await asyncio.to_thread(
                        store.claim_stage1, row["thread_id"], thread_id, row["source_updated_at"],
                        max_running_jobs=self.config.max_rollouts_per_startup,
                    )
                    if claim.status == "claimed":
                        claimed.append((row, claim.ownership_token))
                semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)
                async def extract(row, token):
                    async with semaphore:
                        await self._extract(user_id, row, token)
                await asyncio.gather(*(extract(row, token) for row, token in claimed))
                await self.consolidate(user_id, thread_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Upstream background generation failure does not cancel foreground chat.
                logger.exception("memory_startup_failed", thread_id=thread_id)

    async def _extract(self, user_id: str, row: dict, token: str) -> None:
        store, thread_id = self.store(user_id), row["thread_id"]
        try:
            prefs = await self.runtime.get_user_model_preferences(user_id)
            from vestry.runtime.model_routing.preferences import UserModelPreferences
            prefs = UserModelPreferences.from_payload(prefs)
            client, binding = resolve_provider_client(ModelSlot.MEMORY_EXTRACTION,
                                                      provider_registry=self.providers, prefs=prefs)
            resolved = self.providers.resolve(provider=ProviderName(binding.provider), provider_model=binding.model)
            info = resolved.model_info
            budget = token_limit(info.resolved_context_window() if info else None,
                                 info.effective_context_window_percent if info else 95)
            items = await self.history(user_id).export(thread_id)
            contents = serialize_tiered_input(items, budget)
            stream = await client.create(
                model=binding.model, instructions=render("stage_one_system.md"),
                input=extraction_input(rollout_path=row["rollout_path"], cwd=row["cwd"],
                                       git_branch=row["git_branch"], contents=contents),
                reasoning={"effort": "low"}, max_output_tokens=None, stream=True,
                text={"format": {"type": "json_schema", "name": "memory_extraction",
                                 "strict": True, "schema": EXTRACTION_OUTPUT_SCHEMA}},
            )
            result, completion = "", None
            async for event in stream:
                if isinstance(event, ResponseAssistantMessageDelta):
                    result += event.text
                elif isinstance(event, ResponseAssistantMessageDone) and not result:
                    result = event.text
                elif isinstance(event, ResponseCompleted):
                    completion = event
                    break
            if completion is None or _response_terminal_disposition(completion) != "completed":
                raise RuntimeError("memory extraction did not complete")
            output = ExtractionOutput.model_validate_json(result)
            summary = truncate_text(redact_secrets(output.rollout_summary), ROLLOUT_SUMMARY_MAX_BYTES)
            await asyncio.to_thread(store.finish_stage1, thread_id, token, row["source_updated_at"],
                                    summary=summary, slug=redact_secrets(output.rollout_slug))
        except asyncio.CancelledError:
            # A cancelled worker keeps its durable lease; another process reclaims it.
            raise
        except Exception as exc:
            await asyncio.to_thread(store.fail_stage1, thread_id, token, str(exc))
            logger.exception("memory_extraction_failed", thread_id=thread_id)

    async def add_ad_hoc_note(self, user_id: str, note: NoteArguments) -> dict:
        status = await self.consolidate(user_id, note=note, user_requested=True)
        if status != "succeeded":
            raise RuntimeError(f"Memory update did not finish consolidation: {status}")
        return {}

    async def consolidate(self, user_id: str, worker_id: str | None = None, *,
                          user_requested: bool = False, note: NoteArguments | None = None) -> str:
        with ledger_owner_scope(user_id), ai_usage_scope(user_id=user_id, scenario="memory_generation", run_id=str(uuid4()), session_id=worker_id or str(uuid4())):
            store, root = self.store(user_id), self.files(user_id).root
            worker_id = worker_id or str(uuid4())
            while True:
                claim = await asyncio.to_thread(store.claim_phase2, worker_id,
                                                user_requested=user_requested)
                if not user_requested or claim.status != "skipped_running":
                    break
                # Serialize edits with the existing durable consolidation lease.
                # Do not write notes while another worker is resetting its baseline.
                await asyncio.sleep(1)
            if claim.status != "claimed":
                return claim.status
            token = claim.ownership_token
            heartbeat = None
            try:
                await asyncio.to_thread(prepare_workspace, root)
                await asyncio.to_thread(seed_extension_instructions, root)
                if note is not None:
                    await asyncio.to_thread(self.files(user_id).add_ad_hoc_note, note)
                metadata = await self.history(user_id).enabled_threads()
                selected = await asyncio.to_thread(store.phase2_inputs,
                    limit=self.config.max_raw_memories_for_consolidation,
                    max_unused_days=self.config.max_unused_days, enabled_threads=metadata)
                await asyncio.to_thread(sync_summaries, root, selected)
                await asyncio.to_thread(prune_extension_resources, root)
                changes, diff = await asyncio.to_thread(workspace_diff, root)
                try:
                    valid = valid_summary((root / "memory_summary.md").read_text())
                except (OSError, UnicodeError):
                    valid = False
                if changes or not valid:
                    await asyncio.to_thread(write_workspace_diff, root, changes, diff)
                    client, binding = resolve_provider_client(ModelSlot.MEMORY_CONSOLIDATION,
                                                              provider_registry=self.providers)
                    model_info = self.providers.resolve(
                        provider=ProviderName(binding.provider), provider_model=binding.model,
                    ).model_info
                    async def renew():
                        while True:
                            if not await asyncio.to_thread(store.heartbeat_phase2, token):
                                raise RuntimeError("memory consolidation lease was lost")
                            await asyncio.sleep(JOB_HEARTBEAT_SECONDS)
                    heartbeat = asyncio.create_task(renew())
                    worker = asyncio.create_task(consolidate(root=root, client=client, model=binding.model,
                        prompt=consolidation_prompt(root), parent_policy=self.parent_policy, model_info=model_info))
                    try:
                        done, _ = await asyncio.wait((worker, heartbeat), return_when=asyncio.FIRST_COMPLETED)
                        for task in done:
                            await task
                    finally:
                        worker.cancel()
                        await asyncio.gather(worker, return_exceptions=True)
                    await asyncio.to_thread(validate_artifacts, root)
                    if not await asyncio.to_thread(store.heartbeat_phase2, token):
                        raise RuntimeError("memory consolidation lease was lost before baseline reset")
                    await asyncio.to_thread(reset_baseline, root)
                if not await asyncio.to_thread(store.finish_phase2, token, max([claim.input_watermark, *(row["source_updated_at"] for row in selected)]), selected):
                    raise RuntimeError("memory consolidation completion was not committed")
                return "succeeded"
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await asyncio.to_thread(remove_symlinks, root)
                await asyncio.to_thread(store.fail_phase2, token, str(exc))
                logger.exception("memory_consolidation_failed")
                return "failed"
            finally:
                if heartbeat:
                    heartbeat.cancel()
                    await asyncio.gather(heartbeat, return_exceptions=True)

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
