"""Dream consolidation runner — between-session memory gardener (PR4).

Pipeline (mirrors Claude Code's `runConsolidation`):

1. **Gate check.** Cheap. Reads ``rag_memory_consolidation_log`` and
   ``rag_memory_curated``. Returns one of ``"ok"`` / ``"too_soon"`` /
   ``"too_few_sessions"`` / ``"empty_inventory"``. ``--force`` bypasses
   the time / session minima but never the empty-inventory check.
2. **Single-flight lock.** ``pg_try_advisory_xact_lock`` keyed on the
   user_id hash. Held for the whole apply transaction so a parallel
   loop iteration / slash command / admin POST cannot double-run.
3. **LLM call (outside the txn).** Render the inventory, ask the dream
   prompt for ops, parse + validate. Network latency must NOT hold a
   write transaction open.
4. **Apply (inside one txn, on the locked conn).** All ops compose on
   the same connection via ``CuratedMemoryService``'s ``conn=`` kwarg.
   Any unknown id, ``user_profile`` delete, or apply failure rolls the
   whole batch back — partial consolidations are worse than none.
5. **Bookkeeping.** Stamp ``rag_memory_consolidation_log`` with the
   run outcome + ops_applied count. The next gate check reads from
   here.

Failures never raise into the dream loop or the slash command — they
return a structured ``DreamResult`` so the caller can log + move on.
"""

from __future__ import annotations

import asyncio
import json
import time
import zlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import asyncpg

from vestry.config import Settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream_profile import (
    DREAM_PROFILE_ALLOWED_KEYS,
    DreamProfilePatch,
    DreamProfileService,
)
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.infrastructure.rag.profile_signals import (
    ProfileClaimCandidate,
    ProfileSignalService,
    render_profile_signal_inventory,
)
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry
from vestry.orchestrator.langgraph.types import ProviderName
from vestry.orchestrator.prompts.memory_dream import (
    DREAM_OP_SCHEMA,
    DREAM_SYSTEM_PROMPT,
    build_dream_user_prompt,
)
from vestry.orchestrator.prompts.memory_profile_dream import (
    PROFILE_DREAM_SCHEMA,
    PROFILE_DREAM_SYSTEM_PROMPT,
    build_profile_dream_user_prompt,
)
from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_TYPES

logger = get_logger(__name__)

_CONSOLIDATION_SOURCE = "consolidation"
# Arbitrary 31-bit positive tag for the "vestry-dream" namespace.
# ``pg_try_advisory_xact_lock(int4, int4)`` rejects anything outside the
# signed-int32 range; the previous 0x7E517D5EAD constant was 39 bits and
# crashed every apply call with "value out of int32 range" the first time
# the lock was actually taken.
_DREAM_LOCK_NAMESPACE = 0x517D5EAD  # 1366972077, fits in int4
_DEFAULT_DREAM_MAX_OUTPUT_TOKENS = 3500
_DEFAULT_DREAM_TEMPERATURE = 0.0
_DREAM_TRANSACTION_EVIDENCE_LIMIT = 15
_DREAM_SESSION_EVIDENCE_SESSION_LIMIT = 5
_DREAM_SESSION_EVIDENCE_INTERACTION_LIMIT = 4
_DREAM_SESSION_EVIDENCE_TOTAL_LIMIT = 12
_INVENTORY_BODY_EXCERPT_CHARS = 320
_MEMORY_SNAPSHOT_BODY_EXCERPT_CHARS = 360
_PROTECTED_DELETE_TYPES: frozenset[str] = frozenset({"user_profile"})
_PROFILE_FORBIDDEN_TERMS: frozenset[str] = frozenset(
    {
        "自控力差",
        "自控",
        "懒惰",
        "冲动消费",
        "成瘾",
        "政治倾向",
        "宗教",
        "医疗",
        "健康状况",
        "性取向",
        "婚姻",
        "伴侣",
        "relationship",
        "sexual",
        "religion",
        "political",
        "medical",
        "health condition",
        "addiction",
        "lazy",
        "impulsive",
    }
)


# ---------------------------------------------------------------------------
# Public result + status types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DreamGate:
    """Outcome of ``DreamRunner.gate_check``."""

    status: str  # "ok" | "too_soon" | "too_few_sessions" | "empty_inventory"
    last_consolidated_at: datetime | None = None
    sessions_since_last: int = 0
    inventory_size: int = 0
    profile_candidate_count: int = 0
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class DreamResult:
    """Outcome of ``DreamRunner.run``."""

    status: str  # "applied" | "no_op" | "skipped" | "error"
    reason: str | None = None
    ops_proposed: int = 0
    ops_applied: int = 0
    deleted_ids: tuple[UUID, ...] = ()
    superseded_ids: tuple[UUID, ...] = ()
    rewritten_ids: tuple[UUID, ...] = ()
    error: str | None = None


@dataclass(slots=True)
class _DreamApplyOutcome:
    ops_applied: int = 0
    deleted_ids: list[UUID] = field(default_factory=list)
    superseded_ids: list[UUID] = field(default_factory=list)
    rewritten_ids: list[UUID] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _DreamLLMResult:
    ops: list[dict[str, Any]]
    usage: dict[str, Any]
    latency_ms: float


@dataclass(frozen=True, slots=True)
class _ProfileApplyPlan:
    title: str
    patches: tuple[DreamProfilePatch, ...]
    confidence: float
    evidence_ids: tuple[str, ...]
    base_revision_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class _DreamInputEvidence:
    transactions: list[dict[str, Any]]
    transaction_total: int
    sessions: list[dict[str, Any]]

    @property
    def has_context(self) -> bool:
        return bool(self.transactions or self.sessions)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


class DreamRunner:
    """Per-process runner; safe to share across the loop, slash commands,
    and admin POSTs because all single-flight gating happens at the
    Postgres advisory-lock layer rather than in Python."""

    def __init__(
        self,
        *,
        memory: MemoryService,
        curated: CuratedMemoryService,
        provider_registry: ProviderRegistry,
        settings: Settings,
        provider: ProviderName | str | None = None,
        provider_model: str | None = None,
        profile_signals: ProfileSignalService | None = None,
        dream_profiles: DreamProfileService | None = None,
        transaction_repository: Any | None = None,
    ) -> None:
        self._memory = memory
        self._curated = curated
        self._provider_registry = provider_registry
        self._settings = settings
        self._provider = provider or ProviderName.XAI
        self._provider_model = (
            provider_model
            or settings.extract_memories_model
            or settings.ai_critic_model
        )
        self._profile_signals = (
            profile_signals
            if profile_signals is not None
            else ProfileSignalService(memory_service=memory)
            if settings.use_curated_memory
            else None
        )
        self._dream_profiles = dream_profiles or DreamProfileService(
            memory_service=memory
        )
        self._transaction_repository = transaction_repository
        # Per-user in-process lock layered on top of the Postgres
        # advisory lock — keeps the LLM call (which happens *before*
        # we open the txn) from starting twice for the same user in
        # the same process. Cross-process collision is still caught by
        # the advisory lock inside ``_apply_in_txn``.
        self._user_locks: dict[str, asyncio.Lock] = {}
        self._user_locks_guard = asyncio.Lock()

    @property
    def model(self) -> str:
        return self._provider_model

    @property
    def provider(self) -> ProviderName | str:
        return self._provider

    @property
    def provider_model(self) -> str | None:
        return self._provider_model

    async def _user_lock(self, user_id: str) -> asyncio.Lock:
        async with self._user_locks_guard:
            lock = self._user_locks.get(user_id)
            if lock is None:
                lock = asyncio.Lock()
                self._user_locks[user_id] = lock
            return lock

    # ------------------------------------------------------------------
    # Gate
    # ------------------------------------------------------------------

    async def gate_check(self, *, user_id: str) -> DreamGate:
        """Cheap pre-flight: only reads, no LLM, no writes.

        Used by the loop to skip users whose Dream financial profile has no
        new evidence. ``run(force=True)`` bypasses the timing/evidence gate.
        """
        async with self._memory._connection() as conn:
            log_row = await conn.fetchrow(
                """
                SELECT last_consolidated_at
                FROM rag_memory_consolidation_log
                WHERE user_id = $1
                """,
                user_id,
            )
            sessions_since = await self._sessions_since(
                conn=conn,
                user_id=user_id,
                since=log_row["last_consolidated_at"] if log_row else None,
            )
        profile_candidates = await self._profile_candidates_for_dream(user_id=user_id)
        profile_candidate_count = len(profile_candidates)
        evidence_count = int(sessions_since or 0) + profile_candidate_count

        last_at = log_row["last_consolidated_at"] if log_row else None

        if evidence_count == 0:
            return DreamGate(
                status="no_new_evidence",
                last_consolidated_at=last_at,
                sessions_since_last=sessions_since,
                inventory_size=evidence_count,
                profile_candidate_count=profile_candidate_count,
            )

        if last_at is not None:
            elapsed = datetime.now(timezone.utc) - last_at
            min_hours = float(self._settings.dream_min_hours)
            if elapsed.total_seconds() < min_hours * 3600.0:
                elapsed_hours = elapsed.total_seconds() / 3600.0
                return DreamGate(
                    status="too_soon",
                    last_consolidated_at=last_at,
                    sessions_since_last=sessions_since,
                    inventory_size=evidence_count,
                    profile_candidate_count=profile_candidate_count,
                    detail=f"elapsed_hours={elapsed_hours:.1f} min={min_hours:.1f}",
                )

        min_evidence = int(self._settings.dream_min_sessions)
        if evidence_count < min_evidence:
            return DreamGate(
                status="too_little_evidence",
                last_consolidated_at=last_at,
                sessions_since_last=sessions_since,
                inventory_size=evidence_count,
                profile_candidate_count=profile_candidate_count,
                detail=f"evidence_since={evidence_count} min={min_evidence}",
            )

        return DreamGate(
            status="ok",
            last_consolidated_at=last_at,
            sessions_since_last=sessions_since,
            inventory_size=evidence_count,
            profile_candidate_count=profile_candidate_count,
        )

    @staticmethod
    async def _sessions_since(
        *,
        conn: asyncpg.Connection,
        user_id: str,
        since: datetime | None,
    ) -> int:
        """Distinct curated-memory ``source_session_id`` values written
        by ``user_id`` since ``since``.

        We deliberately use the curated table itself as the activity
        signal: any write (inline ``remember`` or background extractor)
        produces a row, so this is a faithful proxy for "the user
        actually used Vestry that session" without needing a separate
        sessions-by-user table.
        """
        if since is None:
            row = await conn.fetchval(
                """
                SELECT COUNT(DISTINCT source_session_id)
                FROM rag_memory_curated
                WHERE user_id = $1
                  AND source_session_id IS NOT NULL
                """,
                user_id,
            )
        else:
            row = await conn.fetchval(
                """
                SELECT COUNT(DISTINCT source_session_id)
                FROM rag_memory_curated
                WHERE user_id = $1
                  AND source_session_id IS NOT NULL
                  AND created_at > $2
                """,
                user_id,
                since,
            )
        return int(row or 0)

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    async def run(
        self,
        *,
        user_id: str,
        force: bool = False,
        recent_session_summary: str | None = None,
        progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        cancel_checker: Callable[[], Awaitable[bool]] | None = None,
    ) -> DreamResult:
        """Run one consolidation pass for ``user_id``.

        ``force=True`` skips the time + session minima but still requires
        a non-empty inventory and respects the advisory lock.
        """
        async def emit(
            event: str,
            *,
            phase: str | None = None,
            message: str,
            payload: dict[str, Any] | None = None,
        ) -> None:
            if progress is None:
                return
            try:
                await progress(
                    {
                        "event": event,
                        "phase": phase,
                        "message": message,
                        "payload": self._json_safe(payload or {}),
                    }
                )
            except Exception as exc:
                logger.warning(
                    "dream_progress_callback_failed",
                    user_id=user_id,
                    progress_event=event,
                    phase=phase,
                    error=str(exc),
                )

        async def is_cancelled(*, phase: str) -> bool:
            if cancel_checker is None:
                return False
            try:
                return bool(await cancel_checker())
            except Exception as exc:
                logger.warning(
                    "dream_cancel_check_failed",
                    user_id=user_id,
                    phase=phase,
                    error=str(exc),
                )
                return False

        async def cancelled_result(*, phase: str) -> DreamResult:
            await emit(
                "run_cancelled",
                phase=phase,
                message="Dream run cancelled",
                payload={"reason": "cancelled"},
            )
            return DreamResult(status="skipped", reason="cancelled")

        if not user_id:
            await emit(
                "run_failed",
                phase="gate",
                message="Dream run failed",
                payload={"reason": "missing_user_id"},
            )
            return DreamResult(status="error", reason="missing_user_id")

        gate = await self.gate_check(user_id=user_id)
        await emit(
            "gate_checked",
            phase="gate",
            message="Dream gate checked",
            payload=self._gate_payload(gate),
        )
        input_evidence = await self._load_input_evidence(user_id=user_id)
        await emit(
            "input_evidence_loaded",
            phase="evidence",
            message="Dream input evidence loaded",
            payload=self._input_evidence_payload(input_evidence),
        )
        if not force:
            if gate.status == "empty_inventory" and input_evidence.has_context:
                pass
            elif gate.status != "ok":
                await emit(
                    "run_completed",
                    phase="complete",
                    message="Dream run skipped by gate",
                    payload={"status": "skipped", "reason": gate.status},
                )
                return DreamResult(status="skipped", reason=gate.status)
        else:
            if gate.status == "empty_inventory" and not input_evidence.has_context:
                await emit(
                    "run_completed",
                    phase="complete",
                    message="Dream run skipped by gate",
                    payload={"status": "skipped", "reason": "empty_inventory"},
                )
                return DreamResult(status="skipped", reason="empty_inventory")

        per_user = await self._user_lock(user_id)
        if per_user.locked():
            await emit(
                "run_completed",
                phase="complete",
                message="Dream run skipped because another run is active",
                payload={"status": "skipped", "reason": "in_process_inflight"},
            )
            return DreamResult(status="skipped", reason="in_process_inflight")

        async with per_user:
            if await is_cancelled(phase="inventory"):
                return await cancelled_result(phase="inventory")

            try:
                memories = await self._curated.list_for_user(
                    user_id=user_id, limit=200
                )
                profile_candidates = await self._profile_candidates_for_dream(
                    user_id=user_id
                )
            except Exception as exc:
                logger.warning(
                    "dream_inventory_load_failed", user_id=user_id, error=str(exc)
                )
                await emit(
                    "run_failed",
                    phase="inventory",
                    message="Dream inventory load failed",
                    payload={"error": str(exc)},
                )
                return DreamResult(status="error", error=str(exc))

            await emit(
                "inventory_loaded",
                phase="inventory",
                message="Dream inventory loaded",
                payload={
                    "memory_count": len(memories),
                    "profile_candidate_count": len(profile_candidates),
                },
            )

            if (
                not memories
                and not profile_candidates
                and not input_evidence.has_context
            ):
                await emit(
                    "run_completed",
                    phase="complete",
                    message="Dream run skipped because inventory is empty",
                    payload={"status": "skipped", "reason": "empty_inventory"},
                )
                return DreamResult(status="skipped", reason="empty_inventory")

            # Dream no longer gardens curated memories. It owns only the
            # independent financial profile block; memory compaction/gardening
            # must live outside this runner.
            ops: list[dict[str, Any]] = []

            allowed_ids: set[str] = {str(m.id) for m in memories}
            memory_by_id = {str(memory.id): memory for memory in memories}
            await emit(
                "validated_ops",
                phase="validation",
                message="Dream operations validated",
                payload={
                    "ops": [
                        self._validated_op_payload(
                            op=op,
                            allowed_ids=allowed_ids,
                            memory_by_id=memory_by_id,
                        )
                        for op in ops
                    ],
                    "ops_count": len(ops),
                },
            )

            if await is_cancelled(phase="profile"):
                return await cancelled_result(phase="profile")
            profile_plan = await self._prepare_profile_apply_plan(
                user_id=user_id,
                candidates=profile_candidates,
                input_evidence=input_evidence,
                progress=progress,
            )
            profile_pending_failed = bool(profile_candidates) and profile_plan is None
            await emit(
                "profile_planned",
                phase="profile",
                message="Dream profile plan prepared",
                payload=self._profile_plan_payload(
                    candidates=profile_candidates,
                    profile_plan=profile_plan,
                ),
            )

            if await is_cancelled(phase="apply"):
                return await cancelled_result(phase="apply")

            await emit(
                "apply_started",
                phase="apply",
                message="Dream apply transaction started",
                payload={
                    "ops_count": len(ops),
                    "profile_plan_present": profile_plan is not None,
                },
            )
            outcome = await self._apply_in_txn(
                user_id=user_id,
                ops=ops,
                allowed_ids=allowed_ids,
                profile_plan=profile_plan,
            )
            if outcome is None:
                await emit(
                    "apply_completed",
                    phase="apply",
                    message="Dream apply skipped because lock is held elsewhere",
                    payload={
                        "status": "skipped",
                        "reason": "lock_held_elsewhere",
                        "ops_applied": 0,
                    },
                )
                await emit(
                    "run_completed",
                    phase="complete",
                    message="Dream run skipped because lock is held elsewhere",
                    payload={"status": "skipped", "reason": "lock_held_elsewhere"},
                )
                return DreamResult(status="skipped", reason="lock_held_elsewhere")

            failed_apply = outcome.ops_applied < 0
            if failed_apply:
                await emit(
                    "apply_completed",
                    phase="apply",
                    message="Dream apply transaction failed",
                    payload={"status": "error", "ops_applied": 0},
                )
                await self._record_log(
                    user_id=user_id,
                    status="error",
                    ops_applied=0,
                    failure_reason="apply_failed_rolled_back",
                    stamp_consolidated=False,
                )
                await emit(
                    "run_failed",
                    phase="complete",
                    message="Dream run failed",
                    payload={
                        "status": "error",
                        "reason": "apply_failed",
                        "ops_proposed": len(ops),
                    },
                )
                return DreamResult(
                    status="error",
                    reason="apply_failed",
                    ops_proposed=len(ops),
                )

            total_proposed = len(ops) + (1 if profile_plan is not None else 0)
            total_applied = outcome.ops_applied
            await emit(
                "apply_completed",
                phase="apply",
                message="Dream apply transaction completed",
                payload={
                    "status": "applied" if total_applied else "no_op",
                    "ops_applied": total_applied,
                    "deleted_ids": [str(item) for item in outcome.deleted_ids],
                    "superseded_ids": [str(item) for item in outcome.superseded_ids],
                    "rewritten_ids": [str(item) for item in outcome.rewritten_ids],
                },
            )

            if total_proposed == 0:
                await self._record_log(
                    user_id=user_id,
                    status="no_op",
                    ops_applied=0,
                    failure_reason=None,
                    stamp_consolidated=True,
                )
                await emit(
                    "run_completed",
                    phase="complete",
                    message="Dream run completed with no operations",
                    payload={"status": "no_op", "ops_proposed": 0, "ops_applied": 0},
                )
                return DreamResult(status="no_op", ops_proposed=0, ops_applied=0)

            if total_applied == 0:
                await self._record_log(
                    user_id=user_id,
                    status="no_op",
                    ops_applied=0,
                    failure_reason=None,
                    stamp_consolidated=not profile_pending_failed,
                )
                await emit(
                    "run_completed",
                    phase="complete",
                    message="Dream run completed with no applied operations",
                    payload={
                        "status": "no_op",
                        "ops_proposed": total_proposed,
                        "ops_applied": 0,
                    },
                )
                return DreamResult(
                    status="no_op", ops_proposed=total_proposed, ops_applied=0
                )

            await self._record_log(
                user_id=user_id,
                status="applied",
                ops_applied=total_applied,
                failure_reason=None,
                stamp_consolidated=not profile_pending_failed,
            )
            await emit(
                "run_completed",
                phase="complete",
                message="Dream run applied changes",
                payload={
                    "status": "applied",
                    "ops_proposed": total_proposed,
                    "ops_applied": total_applied,
                    "deleted_ids": [str(item) for item in outcome.deleted_ids],
                    "superseded_ids": [str(item) for item in outcome.superseded_ids],
                    "rewritten_ids": [str(item) for item in outcome.rewritten_ids],
                },
            )
            return DreamResult(
                status="applied",
                ops_proposed=total_proposed,
                ops_applied=total_applied,
                deleted_ids=tuple(outcome.deleted_ids),
                superseded_ids=tuple(outcome.superseded_ids),
                rewritten_ids=tuple(outcome.rewritten_ids),
            )

    # ------------------------------------------------------------------
    # Inventory rendering + LLM call
    # ------------------------------------------------------------------

    @staticmethod
    def _render_inventory(memories: list[CuratedMemory]) -> str:
        lines: list[str] = []
        now = datetime.now(timezone.utc)
        for m in memories:
            body = (m.body or "").strip().replace("\n", " ")
            if len(body) > _INVENTORY_BODY_EXCERPT_CHARS:
                body = body[:_INVENTORY_BODY_EXCERPT_CHARS - 1] + "…"
            age_days = max(0, (now - m.updated_at).days) if m.updated_at else 0
            lines.append(
                f"- id={m.id} type={m.memory_type} confidence={m.confidence:.2f} "
                f"age_days={age_days}\n  title: {m.title}\n  body: {body}"
            )
        return "\n".join(lines)

    @staticmethod
    def _gate_payload(gate: DreamGate) -> dict[str, Any]:
        return {
            "status": gate.status,
            "last_consolidated_at": (
                gate.last_consolidated_at.isoformat()
                if gate.last_consolidated_at is not None
                else None
            ),
            "sessions_since_last": gate.sessions_since_last,
            "inventory_size": gate.inventory_size,
            "profile_candidate_count": gate.profile_candidate_count,
            "detail": gate.detail,
        }

    @classmethod
    def _validated_op_payload(
        cls,
        *,
        op: dict[str, Any],
        allowed_ids: set[str],
        memory_by_id: dict[str, CuratedMemory] | None = None,
    ) -> dict[str, Any]:
        kind = op.get("op")
        target_id = str(op.get("memory_id") or "")
        structural_status = "checked"
        if kind not in {"delete", "supersede", "rewrite", "no_op"}:
            structural_status = "invalid_op"
        elif kind != "no_op" and target_id not in allowed_ids:
            structural_status = "invalid_target"
        elif kind in {"supersede", "rewrite"} and (
            not isinstance(op.get("new_title"), str)
            or not op.get("new_title", "").strip()
            or not isinstance(op.get("new_body"), str)
            or not op.get("new_body", "").strip()
        ):
            structural_status = "invalid_proposal"

        payload: dict[str, Any] = {
            "op": kind,
            "target_id": target_id or None,
            "reason": op.get("reason"),
            "proposed_title": op.get("new_title"),
            "proposed_body": op.get("new_body"),
            "validation_stage": "pre_apply",
            "structural_status": structural_status,
            "apply_status": "pending",
        }
        merged_ids = op.get("merged_ids")
        if isinstance(merged_ids, list):
            payload["merged_ids"] = [str(item) for item in merged_ids]
        memory_by_id = memory_by_id or {}
        if target_id and target_id in memory_by_id:
            payload["target_memory"] = cls._memory_snapshot_payload(
                memory_by_id[target_id]
            )
        if isinstance(merged_ids, list):
            payload["merged_memories"] = [
                cls._memory_snapshot_payload(memory_by_id[str(item)])
                for item in merged_ids
                if str(item) in memory_by_id
            ]
        return cls._json_safe(payload)

    @classmethod
    def _memory_snapshot_payload(cls, memory: CuratedMemory) -> dict[str, Any]:
        return {
            "id": str(memory.id),
            "memory_type": memory.memory_type,
            "title": memory.title,
            "body_excerpt": cls._single_line(
                memory.body,
                limit=_MEMORY_SNAPSHOT_BODY_EXCERPT_CHARS,
            ),
        }

    @staticmethod
    def _profile_plan_payload(
        *,
        candidates: list[ProfileClaimCandidate],
        profile_plan: _ProfileApplyPlan | None,
    ) -> dict[str, Any]:
        if profile_plan is None:
            return {
                "candidate_count": len(candidates),
                "planned": False,
            }
        return {
            "candidate_count": len(candidates),
            "planned": True,
            "proposed_title": profile_plan.title,
            "section_patches": [
                {
                    "key": patch.key,
                    "action": patch.action,
                    "content": patch.content,
                    "reason": patch.reason,
                }
                for patch in profile_plan.patches
            ],
            "confidence": profile_plan.confidence,
            "evidence_ids": list(profile_plan.evidence_ids),
            "base_revision_id": (
                str(profile_plan.base_revision_id)
                if profile_plan.base_revision_id is not None
                else None
            ),
        }

    @classmethod
    def _extract_usage_payload(cls, response: Any) -> dict[str, Any]:
        for key in (
            "usage",
            "usage_metadata",
            "usageMetadata",
            "token_usage",
            "tokenUsage",
        ):
            value = cls._get_response_value(response, key)
            if value is not None:
                safe = cls._json_safe(value)
                return safe if isinstance(safe, dict) else {"value": safe}
        return {}

    @staticmethod
    def _get_response_value(response: Any, key: str) -> Any:
        if isinstance(response, dict):
            return response.get(key)
        return getattr(response, key, None)

    @classmethod
    def _json_safe(cls, value: Any) -> Any:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, UUID):
            return str(value)
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, dict):
            return {str(key): cls._json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [cls._json_safe(item) for item in value]
        return str(value)

    def _resolved_model_name(self, resolved: Any) -> str:
        model = getattr(resolved, "model", None)
        if isinstance(model, str) and model.strip():
            return model.strip()
        return self._provider_model

    async def _invoke_llm(
        self,
        *,
        user_id: str,
        inventory: str,
        recent_session_summary: str | None,
    ) -> _DreamLLMResult:
        resolved = self._provider_registry.resolve(
            provider=self._provider,
            provider_model=self._provider_model,
        )
        client = resolved.client
        if not getattr(client, "enabled", False):
            provider_name = getattr(
                getattr(resolved, "name", None),
                "value",
                self._provider,
            )
            raise RuntimeError(
                f"{provider_name} provider is disabled; dream runner cannot run"
            )

        user_prompt = build_dream_user_prompt(
            user_id=user_id,
            inventory=inventory,
            recent_session_summary=recent_session_summary,
        )
        started_at = time.monotonic()
        response = await client.create(
            model=self._resolved_model_name(resolved),
            input=[
                {"role": "system", "content": DREAM_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            stream=False,
            temperature=_DEFAULT_DREAM_TEMPERATURE,
            max_output_tokens=_DEFAULT_DREAM_MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", **DREAM_OP_SCHEMA}},
        )
        latency_ms = round((time.monotonic() - started_at) * 1000.0, 3)
        usage = self._extract_usage_payload(response)

        text = self._extract_response_text(response)
        if not text:
            return _DreamLLMResult(ops=[], usage=usage, latency_ms=latency_ms)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            logger.warning(
                "dream_invalid_json",
                user_id=user_id,
                error=str(exc),
                completion_text_length=len(text),
                completion_text_omitted=True,
            )
            return _DreamLLMResult(ops=[], usage=usage, latency_ms=latency_ms)
        if not isinstance(parsed, dict):
            return _DreamLLMResult(ops=[], usage=usage, latency_ms=latency_ms)
        ops = parsed.get("ops")
        if not isinstance(ops, list):
            return _DreamLLMResult(ops=[], usage=usage, latency_ms=latency_ms)

        clean: list[dict[str, Any]] = []
        for op in ops:
            if not isinstance(op, dict):
                continue
            kind = op.get("op")
            if kind == "no_op":
                continue
            clean.append(op)
        return _DreamLLMResult(ops=clean, usage=usage, latency_ms=latency_ms)

    @staticmethod
    def _extract_response_text(response: Any) -> str:
        from vestry.infrastructure.clients.xai_responses import extract_response_text

        text = extract_response_text(response)
        if text:
            return text
        if isinstance(response, dict):
            output_text = response.get("output_text")
            if isinstance(output_text, str):
                return output_text
        return ""

    # ------------------------------------------------------------------
    # Profile synthesis
    # ------------------------------------------------------------------

    async def _profile_candidates_for_dream(
        self,
        *,
        user_id: str,
    ) -> list[ProfileClaimCandidate]:
        if self._profile_signals is None:
            return []
        try:
            return await self._profile_signals.list_candidates_for_dream(
                user_id=user_id
            )
        except Exception as exc:
            logger.warning(
                "dream_profile_signal_candidates_failed",
                user_id=user_id,
                error=str(exc),
            )
            return []

    async def _run_profile_synthesis(
        self,
        *,
        user_id: str,
        candidates: list[ProfileClaimCandidate] | None = None,
    ) -> int:
        if self._profile_signals is None:
            return 0
        plan = await self._prepare_profile_apply_plan(
            user_id=user_id,
            candidates=candidates,
            input_evidence=await self._load_input_evidence(user_id=user_id),
        )
        if plan is None:
            return 0
        outcome = await self._apply_in_txn(
            user_id=user_id,
            ops=[],
            allowed_ids=set(),
            profile_plan=plan,
        )
        if outcome is None or outcome.ops_applied < 0:
            return 0
        return outcome.ops_applied

    async def _prepare_profile_apply_plan(
        self,
        *,
        user_id: str,
        candidates: list[ProfileClaimCandidate] | None = None,
        input_evidence: _DreamInputEvidence | None = None,
        progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> _ProfileApplyPlan | None:
        if self._profile_signals is None:
            return None
        candidates = (
            candidates
            if candidates is not None
            else await self._profile_candidates_for_dream(user_id=user_id)
        )
        allowed_evidence = {
            evidence_id
            for candidate in candidates
            for evidence_id in candidate.evidence_ids
        }
        input_evidence = input_evidence or await self._load_input_evidence(
            user_id=user_id
        )
        recent_transaction_evidence = self._render_transaction_evidence(
            input_evidence
        )
        conversation_style_evidence = self._render_session_evidence(input_evidence)
        has_context_evidence = any(
            value not in {"", "(none)", "(unavailable)"}
            for value in (recent_transaction_evidence, conversation_style_evidence)
        )
        if not allowed_evidence and not has_context_evidence:
            return None
        try:
            existing_profile = await self._dream_profiles.get_current(user_id=user_id)
            payload = await self._invoke_profile_llm(
                user_id=user_id,
                candidates=candidates,
                existing_profile_body=existing_profile.rendered_markdown,
                recent_transaction_evidence=recent_transaction_evidence,
                conversation_style_evidence=conversation_style_evidence,
                progress=progress,
            )
        except Exception as exc:
            logger.warning(
                "dream_profile_synthesis_failed",
                user_id=user_id,
                error=str(exc),
            )
            return None

        if payload is None:
            return None
        evidence_ids = [
            evidence_id
            for evidence_id in payload["evidence_ids"]
            if evidence_id in allowed_evidence
        ]
        if allowed_evidence and not evidence_ids:
            return None

        title = payload["profile_title"].strip()
        patches = tuple(payload["section_patches"])
        if not patches:
            return None
        audit_patch = self._profile_audit_patch(
            candidates=candidates,
            evidence_ids=evidence_ids,
            confidence=payload["confidence"],
        )
        if audit_patch is not None:
            patches = tuple(
                patch
                for patch in patches
                if patch.key != "evidence_boundary"
            ) + (audit_patch,)
        confidence = float(payload["confidence"])
        return _ProfileApplyPlan(
            title=title,
            patches=patches,
            confidence=confidence,
            evidence_ids=tuple(evidence_ids),
            base_revision_id=existing_profile.current_revision_id,
        )

    async def _invoke_profile_llm(
        self,
        *,
        user_id: str,
        candidates: list[ProfileClaimCandidate],
        existing_profile_body: str | None,
        recent_transaction_evidence: str | None = None,
        conversation_style_evidence: str | None = None,
        progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any] | None:
        resolved = self._provider_registry.resolve(
            provider=self._provider,
            provider_model=self._provider_model,
        )
        client = resolved.client
        if not getattr(client, "enabled", False):
            provider_name = getattr(
                getattr(resolved, "name", None),
                "value",
                self._provider,
            )
            raise RuntimeError(
                f"{provider_name} provider is disabled; dream profile cannot run"
            )

        started_at = time.monotonic()
        response = await client.create(
            model=self._resolved_model_name(resolved),
            input=[
                {"role": "system", "content": PROFILE_DREAM_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_profile_dream_user_prompt(
                        user_id=user_id,
                        existing_profile_body=existing_profile_body,
                        signal_inventory=render_profile_signal_inventory(candidates),
                        recent_transaction_evidence=recent_transaction_evidence,
                        conversation_style_evidence=conversation_style_evidence,
                    ),
                },
            ],
            stream=False,
            temperature=_DEFAULT_DREAM_TEMPERATURE,
            max_output_tokens=_DEFAULT_DREAM_MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", **PROFILE_DREAM_SCHEMA}},
        )
        latency_ms = round((time.monotonic() - started_at) * 1000.0, 3)
        if progress is not None:
            provider_name = getattr(
                getattr(resolved, "name", None),
                "value",
                self._provider,
            )
            try:
                await progress(
                    {
                        "event": "profile_llm_completed",
                        "phase": "profile",
                        "message": "Dream profile model call completed",
                        "payload": {
                            "provider": str(provider_name),
                            "model": self._resolved_model_name(resolved),
                            "usage": self._extract_usage_payload(response),
                            "latency_ms": latency_ms,
                        },
                    }
                )
            except Exception as exc:
                logger.warning(
                    "dream_progress_callback_failed",
                    user_id=user_id,
                    progress_event="profile_llm_completed",
                    phase="profile",
                    error=str(exc),
                )
        text = self._extract_response_text(response)
        if not text:
            return None
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            logger.warning(
                "dream_profile_invalid_json",
                user_id=user_id,
                error=str(exc),
                completion_text_length=len(text),
                completion_text_omitted=True,
            )
            return None
        return self._clean_profile_payload(parsed)

    async def _load_input_evidence(self, *, user_id: str) -> _DreamInputEvidence:
        transactions, transaction_total = await self._load_transaction_evidence(
            user_id=user_id
        )
        sessions = await self._load_session_evidence(user_id=user_id)
        return _DreamInputEvidence(
            transactions=transactions,
            transaction_total=transaction_total,
            sessions=sessions,
        )

    async def _load_transaction_evidence(
        self,
        *,
        user_id: str,
    ) -> tuple[list[dict[str, Any]], int]:
        try:
            repo = self._transaction_repository
            if repo is None:
                from vestry.ledger.repositories.transaction import (
                    LedgerTransactionRepository,
                )

                repo = LedgerTransactionRepository(owner_user_id=user_id)
            transactions, total = await repo.get_page(
                page=1,
                limit=_DREAM_TRANSACTION_EVIDENCE_LIMIT,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning("dream_transaction_evidence_failed", error=str(exc))
            return [], 0
        return (
            [self._transaction_evidence_payload(tx) for tx in transactions],
            int(total or 0),
        )

    async def _load_session_evidence(self, *, user_id: str) -> list[dict[str, Any]]:
        try:
            session_ids = await self._memory.get_session_ids(
                limit=_DREAM_SESSION_EVIDENCE_SESSION_LIMIT,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning("dream_session_ids_failed", error=str(exc))
            return []
        rows: list[dict[str, Any]] = []
        for session_id in session_ids:
            try:
                history_fn = getattr(
                    self._memory,
                    "get_active_session_history",
                    self._memory.retrieve_session_history,
                )
                interactions = await history_fn(
                    session_id=session_id,
                    limit=_DREAM_SESSION_EVIDENCE_INTERACTION_LIMIT,
                    user_id=user_id,
                )
            except Exception as exc:
                logger.warning(
                    "dream_session_style_failed",
                    session_id=session_id,
                    error=str(exc),
                )
                continue
            for item in interactions:
                rows.append(self._session_evidence_payload(session_id, item))
                if len(rows) >= _DREAM_SESSION_EVIDENCE_TOTAL_LIMIT:
                    return rows
        return rows

    @classmethod
    def _input_evidence_payload(cls, evidence: _DreamInputEvidence) -> dict[str, Any]:
        return cls._json_safe(
            {
                "transactions": evidence.transactions,
                "transaction_count": len(evidence.transactions),
                "transaction_total": evidence.transaction_total,
                "sessions": evidence.sessions,
                "session_count": len(evidence.sessions),
            }
        )

    @classmethod
    def _render_transaction_evidence(cls, evidence: _DreamInputEvidence) -> str:
        if not evidence.transactions:
            return "(none)"
        lines = [f"total_recent_transactions_available={evidence.transaction_total}"]
        for index, tx in enumerate(evidence.transactions, start=1):
            lines.append(f"{index}. {cls._render_evidence_dict(tx)}")
        return "\n".join(lines)

    @classmethod
    def _render_session_evidence(cls, evidence: _DreamInputEvidence) -> str:
        if not evidence.sessions:
            return "(none)"
        lines: list[str] = []
        for item in evidence.sessions:
            lines.append(
                " | ".join(
                    [
                        "session="
                        f"{cls._single_line(str(item.get('session_id') or ''))}",
                        "interaction="
                        f"{cls._single_line(str(item.get('interaction_id') or ''))}",
                        f"title={cls._single_line(str(item.get('title') or ''))}",
                        f"query={cls._single_line(str(item.get('query') or ''))}",
                        "response_summary="
                        f"{cls._single_line(str(item.get('response_summary') or ''))}",
                        f"tools={cls._json_safe(item.get('tools') or [])}",
                        f"metadata={cls._json_safe(item.get('metadata') or {})}",
                    ]
                )
            )
        return "\n".join(lines)

    @classmethod
    def _render_evidence_dict(cls, item: dict[str, Any]) -> str:
        parts: list[str] = []
        for key, value in item.items():
            if key in {"source_signal_ids"}:
                continue
            parts.append(f"{key}={cls._single_line(str(value))}")
        return "; ".join(parts)

    @classmethod
    def _transaction_evidence_payload(cls, tx: Any) -> dict[str, Any]:
        def attr(name: str) -> Any:
            value = getattr(tx, name, None)
            if hasattr(value, "value"):
                return value.value
            return value

        return cls._json_safe(
            {
                "id": attr("id"),
                "ledger_id": attr("ledger_id"),
                "date": attr("date"),
                "type": attr("transaction_type"),
                "amount": attr("amount"),
                "currency": attr("currency"),
                "description": attr("description"),
                "category": attr("category_path")
                or attr("category_name")
                or attr("category"),
                "category_id": attr("category_id"),
                "account": attr("source_account") or attr("destination_account"),
                "source_account": attr("source_account"),
                "destination_account": attr("destination_account"),
                "tags": attr("tags") or [],
                "created_at": attr("created_at"),
            }
        )

    @classmethod
    def _session_evidence_payload(cls, session_id: str, item: Any) -> dict[str, Any]:
        return cls._json_safe(
            {
                "session_id": session_id,
                "interaction_id": getattr(item, "id", None)
                or getattr(item, "interaction_id", None),
                "title": getattr(item, "title", None),
                "query": getattr(item, "query", None),
                "response_summary": getattr(item, "response_summary", None),
                "created_at": getattr(item, "created_at", None),
                "tools": getattr(item, "tools_used", []) or [],
                "metadata": getattr(item, "interaction_metadata", {}) or {},
            }
        )

    async def _recent_transaction_evidence(self, *, user_id: str) -> str:
        return self._render_transaction_evidence(
            await self._load_input_evidence(user_id=user_id)
        )

    async def _conversation_style_evidence(self, *, user_id: str) -> str:
        return self._render_session_evidence(
            await self._load_input_evidence(user_id=user_id)
        )

    @classmethod
    def _render_transaction_evidence_item(cls, tx: Any) -> str:
        fields = [
            "id",
            "ledger_id",
            "date",
            "transaction_type",
            "amount",
            "currency",
            "description",
            "category",
            "category_id",
            "category_name",
            "category_path",
            "source_account",
            "destination_account",
            "source_account_id",
            "destination_account_id",
            "source_type",
            "destination_type",
            "tags",
            "external_id",
            "journal_entry_id",
            "entry_kind",
            "original_amount",
            "original_currency",
            "settled_amount",
            "settled_currency",
            "executed_fx_rate",
            "fx_fee_amount",
            "fx_fee_currency",
            "fx_rate_source",
            "exclude_from_budget",
            "exclude_from_ei",
            "created_at",
        ]
        parts: list[str] = []
        for field_name in fields:
            value = getattr(tx, field_name, None)
            if hasattr(value, "value"):
                value = value.value
            parts.append(f"{field_name}={cls._single_line(str(value))}")
        return "; ".join(parts)

    @staticmethod
    def _single_line(value: str, *, limit: int = 500) -> str:
        text = " ".join((value or "").split())
        if len(text) > limit:
            return text[: limit - 1] + "…"
        return text

    @staticmethod
    def _clean_profile_payload(parsed: Any) -> dict[str, Any] | None:
        if not isinstance(parsed, dict):
            return None
        title = parsed.get("profile_title")
        raw_patches = parsed.get("section_patches")
        legacy_body = parsed.get("profile_body")
        evidence_ids = parsed.get("evidence_ids")
        confidence = parsed.get("confidence", 0.75)
        if not isinstance(title, str) or not title.strip():
            return None
        patches = DreamRunner._clean_profile_section_patches(
            raw_patches,
            legacy_body=legacy_body,
        )
        if not patches:
            return None
        combined = "\n".join(
            [title, *(patch.content or "" for patch in patches)]
        ).lower()
        if any(term in combined for term in _PROFILE_FORBIDDEN_TERMS):
            return None
        if not isinstance(evidence_ids, list):
            return None
        clean_ids = [
            str(item)
            for item in evidence_ids
            if isinstance(item, str) and item.strip()
        ]
        try:
            confidence_float = float(confidence)
        except (TypeError, ValueError):
            confidence_float = 0.75
        return {
            "profile_title": title,
            "section_patches": patches,
            "confidence": max(0.0, min(1.0, confidence_float)),
            "evidence_ids": clean_ids,
        }

    @staticmethod
    def _clean_profile_section_patches(
        raw_patches: Any,
        *,
        legacy_body: Any = None,
    ) -> list[DreamProfilePatch] | None:
        if raw_patches is None and isinstance(legacy_body, str) and legacy_body.strip():
            raw_patches = [
                {
                    "key": "cashflow_profile",
                    "action": "replace",
                    "content": legacy_body,
                }
            ]
        if not isinstance(raw_patches, list):
            return None
        clean: list[DreamProfilePatch] = []
        seen: set[str] = set()
        for item in raw_patches:
            if not isinstance(item, dict):
                return None
            key = item.get("key")
            action = item.get("action")
            content = item.get("content")
            reason = item.get("reason")
            if key not in DREAM_PROFILE_ALLOWED_KEYS:
                return None
            if key in seen:
                return None
            seen.add(str(key))
            if action not in {"replace", "clear", "keep"}:
                return None
            if action == "replace":
                if not isinstance(content, str) or not content.strip():
                    return None
                clean.append(
                    DreamProfilePatch(
                        key=str(key),
                        action="replace",
                        content=content.strip(),
                    )
                )
            elif action == "clear":
                if not isinstance(reason, str) or not reason.strip():
                    return None
                clean.append(
                    DreamProfilePatch(
                        key=str(key),
                        action="clear",
                        content="",
                        reason=reason.strip(),
                    )
                )
            else:
                clean.append(DreamProfilePatch(key=str(key), action="keep"))
        return clean

    @staticmethod
    def _render_safe_profile_body(
        *,
        candidates: list[ProfileClaimCandidate],
        evidence_ids: list[str],
    ) -> str:
        evidence = set(evidence_ids)
        lines: list[str] = []
        for candidate in candidates:
            if not evidence.intersection(candidate.evidence_ids):
                continue
            lines.append(f"- {candidate.wording}")
        return "\n".join(lines)

    @staticmethod
    def _profile_audit_patch(
        *,
        candidates: list[ProfileClaimCandidate],
        evidence_ids: list[str],
        confidence: float,
    ) -> DreamProfilePatch | None:
        if not evidence_ids:
            return None
        scopes = sorted({candidate.source_scope for candidate in candidates})
        content = (
            f"_Profile evidence: {len(evidence_ids)} signals; "
            f"scope={','.join(scopes)}; confidence={confidence:.2f}; "
            f"evidence_ids={', '.join(evidence_ids[:12])}._"
        )
        return DreamProfilePatch(
            key="evidence_boundary",
            action="replace",
            content=content,
        )

    # ------------------------------------------------------------------
    # Apply transaction
    # ------------------------------------------------------------------

    async def _apply_in_txn(
        self,
        *,
        user_id: str,
        ops: list[dict[str, Any]],
        allowed_ids: set[str],
        profile_plan: _ProfileApplyPlan | None = None,
    ) -> _DreamApplyOutcome | None:
        """Open a single transaction, take the per-user advisory lock,
        and apply every op on that same connection. Returns ``None``
        when the lock could not be taken (single-flight guard);
        returns an outcome with ``ops_applied=-1`` if apply failed and
        the txn was rolled back.
        """
        outcome = _DreamApplyOutcome()

        async with self._memory._connection() as conn:
            tx = conn.transaction()
            await tx.start()
            try:
                lock_ok = await conn.fetchval(
                    "SELECT pg_try_advisory_xact_lock($1, $2)",
                    _DREAM_LOCK_NAMESPACE,
                    self._user_lock_key(user_id),
                )
                if not lock_ok:
                    await tx.rollback()
                    return None

                if not ops and profile_plan is None:
                    await tx.commit()
                    return outcome

                for op in ops:
                    kind = op.get("op")
                    memory_id_raw = op.get("memory_id")
                    try:
                        memory_id = UUID(str(memory_id_raw))
                    except (TypeError, ValueError) as exc:
                        raise ValueError(
                            f"dream op missing valid memory_id: {memory_id_raw!r}"
                        ) from exc
                    if str(memory_id) not in allowed_ids:
                        raise ValueError(
                            f"dream op references unknown id {memory_id}"
                        )

                    if kind in ("supersede", "rewrite"):
                        new_title = op.get("new_title")
                        new_body = op.get("new_body")
                        if not isinstance(new_title, str) or not new_title.strip():
                            raise ValueError("supersede/rewrite missing new_title")
                        if not isinstance(new_body, str) or not new_body.strip():
                            raise ValueError("supersede/rewrite missing new_body")
                        merged_ids_raw = op.get("merged_ids") or []
                        merged_ids: list[UUID] = []
                        if isinstance(merged_ids_raw, list):
                            for raw in merged_ids_raw:
                                try:
                                    merged = UUID(str(raw))
                                except (TypeError, ValueError) as exc:
                                    raise ValueError(
                                        f"merged_ids entry invalid: {raw!r}"
                                    ) from exc
                                if str(merged) not in allowed_ids:
                                    raise ValueError(
                                        f"merged_ids entry unknown: {merged}"
                                    )
                                merged_ids.append(merged)

                        new = await self._curated.supersede(
                            user_id=user_id,
                            old_id=memory_id,
                            new_title=new_title.strip(),
                            new_body=new_body.strip(),
                            source=_CONSOLIDATION_SOURCE,
                            confidence=float(op.get("confidence", 0.7)),
                            conn=conn,
                        )
                        for m in merged_ids:
                            await conn.execute(
                                """
                                UPDATE rag_memory_curated
                                SET superseded_by = $1, updated_at = NOW()
                                WHERE id = $2 AND user_id = $3
                                """,
                                new.id,
                                m,
                                user_id,
                            )
                        outcome.ops_applied += 1
                        if kind == "rewrite":
                            outcome.rewritten_ids.append(new.id)
                        else:
                            outcome.superseded_ids.append(new.id)

                    elif kind == "delete":
                        memory_type = await conn.fetchval(
                            """
                            SELECT memory_type
                            FROM rag_memory_curated
                            WHERE id = $1 AND user_id = $2
                            """,
                            memory_id,
                            user_id,
                        )
                        if memory_type is None:
                            raise ValueError(
                                f"delete target {memory_id} not found"
                            )
                        if memory_type in _PROTECTED_DELETE_TYPES:
                            raise ValueError(
                                "refusing to delete protected "
                                f"memory_type={memory_type} id={memory_id}"
                            )
                        deleted = await self._curated.delete(
                            user_id=user_id, memory_id=memory_id, conn=conn
                        )
                        if not deleted:
                            raise ValueError(
                                f"delete returned 0 rows for id={memory_id}"
                            )
                        outcome.ops_applied += 1
                        outcome.deleted_ids.append(memory_id)

                    elif kind == "no_op":
                        continue
                    else:
                        raise ValueError(f"unknown dream op kind: {kind!r}")

                if profile_plan is not None:
                    if self._profile_signals is None:
                        raise RuntimeError("profile signal service unavailable")
                    new_profile = await self._dream_profiles.apply_patches(
                        user_id=user_id,
                        title=profile_plan.title,
                        base_revision_id=profile_plan.base_revision_id,
                        patches=list(profile_plan.patches),
                        source=_CONSOLIDATION_SOURCE,
                        evidence_payload={"evidence_ids": list(profile_plan.evidence_ids)},
                        model=self.model,
                        run_id=None,
                        conn=conn,
                    )
                    if new_profile.current_revision_id is not None:
                        outcome.rewritten_ids.append(new_profile.current_revision_id)
                    if profile_plan.evidence_ids:
                        marked = await self._profile_signals.mark_consolidated(
                            user_id=user_id,
                            evidence_ids=profile_plan.evidence_ids,
                            conn=conn,
                        )
                        if marked != len(profile_plan.evidence_ids):
                            raise ValueError(
                                "profile evidence consolidation mismatch: "
                                f"marked={marked} "
                                f"expected={len(profile_plan.evidence_ids)}"
                            )
                    outcome.ops_applied += 1

                await tx.commit()
                return outcome
            except Exception as exc:
                logger.warning(
                    "dream_apply_failed",
                    user_id=user_id,
                    error=str(exc),
                )
                await tx.rollback()
                failed = _DreamApplyOutcome()
                failed.ops_applied = -1
                return failed

    @staticmethod
    def _user_lock_key(user_id: str) -> int:
        # 32-bit signed int, deterministic per user. ``adler32`` is fast
        # and we don't need cryptographic strength — only collision
        # avoidance within the dream namespace.
        return zlib.adler32(user_id.encode("utf-8")) & 0x7FFFFFFF

    # ------------------------------------------------------------------
    # Bookkeeping
    # ------------------------------------------------------------------

    async def _record_log(
        self,
        *,
        user_id: str,
        status: str,
        ops_applied: int,
        failure_reason: str | None,
        stamp_consolidated: bool,
    ) -> None:
        try:
            async with self._memory._connection() as conn:
                if stamp_consolidated:
                    await conn.execute(
                        """
                        INSERT INTO rag_memory_consolidation_log (
                            user_id, last_consolidated_at, last_run_status,
                            last_run_ops_applied, last_run_failure_reason, updated_at
                        )
                        VALUES ($1, NOW(), $2, $3, $4, NOW())
                        ON CONFLICT (user_id) DO UPDATE SET
                            last_consolidated_at = NOW(),
                            last_run_status = EXCLUDED.last_run_status,
                            last_run_ops_applied = EXCLUDED.last_run_ops_applied,
                            last_run_failure_reason = EXCLUDED.last_run_failure_reason,
                            updated_at = NOW()
                        """,
                        user_id,
                        status,
                        ops_applied,
                        failure_reason,
                    )
                else:
                    await conn.execute(
                        """
                        INSERT INTO rag_memory_consolidation_log (
                            user_id, last_run_status,
                            last_run_ops_applied, last_run_failure_reason, updated_at
                        )
                        VALUES ($1, $2, $3, $4, NOW())
                        ON CONFLICT (user_id) DO UPDATE SET
                            last_run_status = EXCLUDED.last_run_status,
                            last_run_ops_applied = EXCLUDED.last_run_ops_applied,
                            last_run_failure_reason = EXCLUDED.last_run_failure_reason,
                            updated_at = NOW()
                        """,
                        user_id,
                        status,
                        ops_applied,
                        failure_reason,
                    )
        except Exception as exc:
            logger.warning(
                "dream_log_record_failed",
                user_id=user_id,
                status=status,
                error=str(exc),
            )

    @staticmethod
    def supported_memory_types() -> tuple[str, ...]:
        return MEMORY_TYPES


__all__ = [
    "DreamGate",
    "DreamResult",
    "DreamRunner",
]
