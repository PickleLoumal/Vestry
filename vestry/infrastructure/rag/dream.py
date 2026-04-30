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
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import asyncpg

from vestry.config import Settings
from vestry.infrastructure.debug_agent_ndjson import append_debug_session_log
from vestry.infrastructure.rag.curated import CuratedMemoryService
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
_INVENTORY_BODY_EXCERPT_CHARS = 320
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
class _ProfileApplyPlan:
    title: str
    body: str
    confidence: float
    evidence_ids: tuple[str, ...]
    existing_profile_id: UUID | None = None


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
        model: str | None = None,
        profile_signals: ProfileSignalService | None = None,
    ) -> None:
        self._memory = memory
        self._curated = curated
        self._provider_registry = provider_registry
        self._settings = settings
        self._model = model or settings.extract_memories_model or settings.ai_critic_model
        self._profile_signals = (
            profile_signals
            if profile_signals is not None
            else ProfileSignalService(memory_service=memory)
            if settings.use_curated_memory
            else None
        )
        # Per-user in-process lock layered on top of the Postgres
        # advisory lock — keeps the LLM call (which happens *before*
        # we open the txn) from starting twice for the same user in
        # the same process. Cross-process collision is still caught by
        # the advisory lock inside ``_apply_in_txn``.
        self._user_locks: dict[str, asyncio.Lock] = {}
        self._user_locks_guard = asyncio.Lock()

    @property
    def model(self) -> str:
        return self._model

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

        Used by the loop to skip users whose memories are already
        gardened recently. ``run(force=True)`` bypasses the gate (and
        only checks ``inventory_size > 0`` itself).
        """
        async with self._memory._connection() as conn:  # noqa: SLF001 - intentional
            log_row = await conn.fetchrow(
                """
                SELECT last_consolidated_at
                FROM rag_memory_consolidation_log
                WHERE user_id = $1
                """,
                user_id,
            )
            inventory_size = await conn.fetchval(
                """
                SELECT COUNT(*)
                FROM rag_memory_curated
                WHERE user_id = $1 AND superseded_by IS NULL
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

        last_at = log_row["last_consolidated_at"] if log_row else None

        if (inventory_size or 0) == 0 and profile_candidate_count == 0:
            return DreamGate(
                status="empty_inventory",
                last_consolidated_at=last_at,
                sessions_since_last=sessions_since,
                inventory_size=int(inventory_size or 0),
                profile_candidate_count=profile_candidate_count,
            )

        if last_at is not None:
            elapsed = datetime.now(timezone.utc) - last_at
            min_hours = float(self._settings.dream_min_hours)
            if elapsed.total_seconds() < min_hours * 3600.0:
                return DreamGate(
                    status="too_soon",
                    last_consolidated_at=last_at,
                    sessions_since_last=sessions_since,
                    inventory_size=int(inventory_size or 0),
                    profile_candidate_count=profile_candidate_count,
                    detail=f"elapsed_hours={elapsed.total_seconds()/3600.0:.1f} min={min_hours:.1f}",
                )

        if profile_candidate_count == 0 and sessions_since < int(self._settings.dream_min_sessions):
            return DreamGate(
                status="too_few_sessions",
                last_consolidated_at=last_at,
                sessions_since_last=sessions_since,
                inventory_size=int(inventory_size or 0),
                profile_candidate_count=profile_candidate_count,
                detail=f"sessions_since={sessions_since} min={self._settings.dream_min_sessions}",
            )

        return DreamGate(
            status="ok",
            last_consolidated_at=last_at,
            sessions_since_last=sessions_since,
            inventory_size=int(inventory_size or 0),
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
    ) -> DreamResult:
        """Run one consolidation pass for ``user_id``.

        ``force=True`` skips the time + session minima but still requires
        a non-empty inventory and respects the advisory lock.
        """
        # region agent log
        append_debug_session_log(
            location="dream:run:entry",
            message="dream_runner_run_entry",
            data={"user_id": user_id, "force": force},
            hypothesis_id="H",
            run_id="dream-run-entry",
        )
        # endregion
        if not user_id:
            return DreamResult(status="error", reason="missing_user_id")

        gate = await self.gate_check(user_id=user_id)
        # region agent log
        append_debug_session_log(
            location="dream:run:gate_result",
            message="dream_runner_gate_result",
            data={
                "user_id": user_id,
                "force": force,
                "gate_status": gate.status,
                "sessions_since_last": gate.sessions_since_last,
                "inventory_size": gate.inventory_size,
                "profile_candidate_count": gate.profile_candidate_count,
            },
            hypothesis_id="H",
            run_id="dream-run-entry",
        )
        # endregion
        if not force:
            if gate.status != "ok":
                return DreamResult(status="skipped", reason=gate.status)
        else:
            if gate.status == "empty_inventory":
                return DreamResult(status="skipped", reason="empty_inventory")

        per_user = await self._user_lock(user_id)
        if per_user.locked():
            return DreamResult(status="skipped", reason="in_process_inflight")

        async with per_user:
            try:
                memories = await self._curated.list_for_user(
                    user_id=user_id, limit=200
                )
            except Exception as exc:  # noqa: BLE001 - never raise out
                logger.warning(
                    "dream_inventory_load_failed", user_id=user_id, error=str(exc)
                )
                return DreamResult(status="error", error=str(exc))

            if not memories:
                profile_candidates = await self._profile_candidates_for_dream(
                    user_id=user_id
                )
                if not profile_candidates:
                    return DreamResult(status="skipped", reason="empty_inventory")
            else:
                profile_candidates = await self._profile_candidates_for_dream(
                    user_id=user_id
                )

            # region agent log
            append_debug_session_log(
                location="dream:run:profile_candidates_loaded",
                message="dream_profile_candidates_snapshot",
                data={
                    "user_id": user_id,
                    "curated_memories_count": len(memories),
                    "profile_claim_candidates": len(profile_candidates),
                },
                hypothesis_id="E",
                run_id="dream-profile",
            )
            # endregion

            if memories:
                try:
                    ops = await self._invoke_llm(
                        user_id=user_id,
                        inventory=self._render_inventory(memories),
                        recent_session_summary=recent_session_summary,
                    )
                except Exception as exc:  # noqa: BLE001 - LLM is best-effort
                    logger.warning(
                        "dream_llm_failed", user_id=user_id, error=str(exc)
                    )
                    await self._record_log(
                        user_id=user_id,
                        status="error",
                        ops_applied=0,
                        failure_reason=str(exc)[:500],
                        stamp_consolidated=False,
                    )
                    return DreamResult(status="error", error=str(exc))
            else:
                ops = []

            allowed_ids: set[str] = {str(m.id) for m in memories}
            profile_plan = await self._prepare_profile_apply_plan(
                user_id=user_id,
                candidates=profile_candidates,
            )
            profile_pending_failed = bool(profile_candidates) and profile_plan is None
            # region agent log
            append_debug_session_log(
                location="dream:run:profile_plan_ready",
                message="dream_profile_plan_status",
                data={
                    "user_id": user_id,
                    "plan_built": profile_plan is not None,
                    "pending_failed": profile_pending_failed,
                    "plan_evidence_ids": (
                        len(profile_plan.evidence_ids) if profile_plan else 0
                    ),
                },
                hypothesis_id="E",
                run_id="dream-profile",
            )
            # endregion

            outcome = await self._apply_in_txn(
                user_id=user_id,
                ops=ops,
                allowed_ids=allowed_ids,
                profile_plan=profile_plan,
            )
            if outcome is None:
                return DreamResult(status="skipped", reason="lock_held_elsewhere")

            failed_apply = outcome.ops_applied < 0
            if failed_apply:
                await self._record_log(
                    user_id=user_id,
                    status="error",
                    ops_applied=0,
                    failure_reason="apply_failed_rolled_back",
                    stamp_consolidated=False,
                )
                return DreamResult(
                    status="error",
                    reason="apply_failed",
                    ops_proposed=len(ops),
                )

            total_proposed = len(ops) + len(profile_candidates)
            total_applied = outcome.ops_applied

            if total_proposed == 0:
                await self._record_log(
                    user_id=user_id,
                    status="no_op",
                    ops_applied=0,
                    failure_reason=None,
                    stamp_consolidated=True,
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

    async def _invoke_llm(
        self,
        *,
        user_id: str,
        inventory: str,
        recent_session_summary: str | None,
    ) -> list[dict[str, Any]]:
        resolved = self._provider_registry.resolve(provider=ProviderName.XAI)
        client = resolved.client
        if not getattr(client, "enabled", False):
            raise RuntimeError("xAI provider is disabled; dream runner cannot run")

        user_prompt = build_dream_user_prompt(
            user_id=user_id,
            inventory=inventory,
            recent_session_summary=recent_session_summary,
        )
        response = await client.create(
            model=self._model,
            input=[
                {"role": "system", "content": DREAM_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            stream=False,
            temperature=_DEFAULT_DREAM_TEMPERATURE,
            max_output_tokens=_DEFAULT_DREAM_MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", **DREAM_OP_SCHEMA}},
        )

        text = self._extract_response_text(response)
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            logger.warning(
                "dream_invalid_json",
                user_id=user_id,
                error=str(exc),
                text_excerpt=text[:200],
            )
            return []
        if not isinstance(parsed, dict):
            return []
        ops = parsed.get("ops")
        if not isinstance(ops, list):
            return []

        clean: list[dict[str, Any]] = []
        for op in ops:
            if not isinstance(op, dict):
                continue
            kind = op.get("op")
            if kind == "no_op":
                continue
            clean.append(op)
        return clean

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
        except Exception as exc:  # noqa: BLE001 - profile signals are opportunistic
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
    ) -> _ProfileApplyPlan | None:
        if self._profile_signals is None:
            return None
        candidates = (
            candidates
            if candidates is not None
            else await self._profile_candidates_for_dream(user_id=user_id)
        )
        if not candidates:
            return None

        allowed_evidence = {
            evidence_id for candidate in candidates for evidence_id in candidate.evidence_ids
        }
        if not allowed_evidence:
            return None
        try:
            existing_profiles = await self._curated.list_for_user(
                user_id=user_id,
                memory_type="user_profile",
                limit=1,
            )
            payload = await self._invoke_profile_llm(
                user_id=user_id,
                candidates=candidates,
                existing_profile_body=(
                    existing_profiles[0].body if existing_profiles else None
                ),
            )
        except Exception as exc:  # noqa: BLE001 - do not poison classic dream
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
        if not evidence_ids:
            return None

        title = payload["profile_title"].strip()
        safe_body = self._render_safe_profile_body(
            candidates=candidates,
            evidence_ids=evidence_ids,
        )
        if not safe_body:
            return None
        body = self._append_profile_audit_footer(
            body=safe_body,
            candidates=candidates,
            evidence_ids=evidence_ids,
            confidence=payload["confidence"],
        )
        confidence = float(payload["confidence"])
        return _ProfileApplyPlan(
            title=title,
            body=body,
            confidence=confidence,
            evidence_ids=tuple(evidence_ids),
            existing_profile_id=existing_profiles[0].id if existing_profiles else None,
        )

    async def _invoke_profile_llm(
        self,
        *,
        user_id: str,
        candidates: list[ProfileClaimCandidate],
        existing_profile_body: str | None,
    ) -> dict[str, Any] | None:
        resolved = self._provider_registry.resolve(provider=ProviderName.XAI)
        client = resolved.client
        if not getattr(client, "enabled", False):
            raise RuntimeError("xAI provider is disabled; dream profile cannot run")

        response = await client.create(
            model=self._model,
            input=[
                {"role": "system", "content": PROFILE_DREAM_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_profile_dream_user_prompt(
                        user_id=user_id,
                        existing_profile_body=existing_profile_body,
                        signal_inventory=render_profile_signal_inventory(candidates),
                    ),
                },
            ],
            stream=False,
            temperature=_DEFAULT_DREAM_TEMPERATURE,
            max_output_tokens=_DEFAULT_DREAM_MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", **PROFILE_DREAM_SCHEMA}},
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
                text_excerpt=text[:200],
            )
            return None
        return self._clean_profile_payload(parsed)

    @staticmethod
    def _clean_profile_payload(parsed: Any) -> dict[str, Any] | None:
        if not isinstance(parsed, dict):
            return None
        title = parsed.get("profile_title")
        body = parsed.get("profile_body")
        evidence_ids = parsed.get("evidence_ids")
        confidence = parsed.get("confidence", 0.75)
        if not isinstance(title, str) or not title.strip():
            return None
        if not isinstance(body, str) or not body.strip():
            return None
        combined = f"{title}\n{body}".lower()
        if any(term in combined for term in _PROFILE_FORBIDDEN_TERMS):
            return None
        if not isinstance(evidence_ids, list):
            return None
        clean_ids = [str(item) for item in evidence_ids if isinstance(item, str) and item.strip()]
        if not clean_ids:
            return None
        try:
            confidence_float = float(confidence)
        except (TypeError, ValueError):
            confidence_float = 0.75
        return {
            "profile_title": title,
            "profile_body": body,
            "confidence": max(0.0, min(1.0, confidence_float)),
            "evidence_ids": clean_ids,
        }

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
    def _append_profile_audit_footer(
        *,
        body: str,
        candidates: list[ProfileClaimCandidate],
        evidence_ids: list[str],
        confidence: float,
    ) -> str:
        scopes = sorted({candidate.source_scope for candidate in candidates})
        footer = (
            "\n\n"
            f"_Profile evidence: {len(evidence_ids)} signals; "
            f"scope={','.join(scopes)}; confidence={confidence:.2f}; "
            f"evidence_ids={', '.join(evidence_ids[:12])}._"
        )
        return f"{body}{footer}"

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

        async with self._memory._connection() as conn:  # noqa: SLF001 - intentional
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
                    except (TypeError, ValueError):
                        raise ValueError(
                            f"dream op missing valid memory_id: {memory_id_raw!r}"
                        )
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
                                except (TypeError, ValueError):
                                    raise ValueError(
                                        f"merged_ids entry invalid: {raw!r}"
                                    )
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
                            "SELECT memory_type FROM rag_memory_curated WHERE id = $1 AND user_id = $2",
                            memory_id,
                            user_id,
                        )
                        if memory_type is None:
                            raise ValueError(
                                f"delete target {memory_id} not found"
                            )
                        if memory_type in _PROTECTED_DELETE_TYPES:
                            raise ValueError(
                                f"refusing to delete protected memory_type={memory_type} id={memory_id}"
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
                    if profile_plan.existing_profile_id is not None:
                        new_profile = await self._curated.supersede(
                            user_id=user_id,
                            old_id=profile_plan.existing_profile_id,
                            new_title=profile_plan.title,
                            new_body=profile_plan.body,
                            source=_CONSOLIDATION_SOURCE,
                            confidence=profile_plan.confidence,
                            conn=conn,
                        )
                        outcome.rewritten_ids.append(new_profile.id)
                    else:
                        new_profile = await self._curated.write(
                            user_id=user_id,
                            memory_type="user_profile",
                            title=profile_plan.title,
                            body=profile_plan.body,
                            source=_CONSOLIDATION_SOURCE,
                            confidence=profile_plan.confidence,
                            conn=conn,
                        )
                        outcome.superseded_ids.append(new_profile.id)
                    marked = await self._profile_signals.mark_consolidated(
                        profile_plan.evidence_ids,
                        conn=conn,
                    )
                    if marked != len(profile_plan.evidence_ids):
                        raise ValueError(
                            "profile evidence consolidation mismatch: "
                            f"marked={marked} expected={len(profile_plan.evidence_ids)}"
                        )
                    outcome.ops_applied += 1
                    # region agent log
                    append_debug_session_log(
                        location="dream:_apply_in_txn:profile_applied",
                        message="dream_profile_curated_and_marked",
                        data={
                            "user_id": user_id,
                            "evidence_rows_marked": marked,
                            "superseded_existing": (
                                profile_plan.existing_profile_id is not None
                            ),
                        },
                        hypothesis_id="E",
                        run_id="dream-profile",
                    )
                    # endregion

                await tx.commit()
                return outcome
            except Exception as exc:  # noqa: BLE001 - rollback envelope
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
            async with self._memory._connection() as conn:  # noqa: SLF001 - intentional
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
        except Exception as exc:  # noqa: BLE001 - never raise from bookkeeping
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
