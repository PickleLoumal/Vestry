"""Actor-scoped current-user memory and Dream use cases."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import DreamProfileService
from vestry.infrastructure.rag.profile_signals import ProfileSignalService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    LedgerModel,
    TransactionModel,
)
from vestry.orchestrator.chat_model_modes import (
    chat_model_mode_ids,
    coerce_chat_model_mode_id,
    resolve_chat_model_mode,
)


class MemoryDreamFacade:
    """Application facade for current-user memory and Dream workflows."""

    def __init__(
        self,
        *,
        curated: Any,
        memory: Any,
        dream_jobs: Any | None,
        settings: Any,
    ) -> None:
        self._curated = curated
        self._memory = memory
        self._dream_jobs = dream_jobs
        self._settings = settings

    async def list_curated(
        self,
        ctx: UseCaseContext,
        *,
        memory_type: str | None,
        limit: int,
    ) -> list[Any]:
        return await self._curated.list_for_user(
            user_id=ctx.subject_user_id,
            memory_type=memory_type,
            limit=limit,
        )

    async def get_dream_profile(self, ctx: UseCaseContext) -> Any:
        return await DreamProfileService(memory_service=self._memory).get_current(
            user_id=ctx.subject_user_id,
        )

    async def patch_dream_profile(
        self,
        ctx: UseCaseContext,
        *,
        title: str,
        base_revision_id: UUID | None,
        patches: list[dict[str, Any]],
    ) -> Any:
        return await DreamProfileService(
            memory_service=self._memory
        ).apply_user_patches(
            user_id=ctx.subject_user_id,
            title=title,
            base_revision_id=base_revision_id,
            patches=patches,
        )

    async def create_curated(
        self,
        ctx: UseCaseContext,
        *,
        memory_type: str,
        title: str,
        body: str,
        source_session_id: str | None,
        confidence: float,
    ) -> Any:
        return await self._curated.write(
            user_id=ctx.subject_user_id,
            memory_type=memory_type,
            title=title,
            body=body,
            source="user_edit",
            source_session_id=source_session_id,
            confidence=confidence,
        )

    async def edit_curated(
        self,
        ctx: UseCaseContext,
        *,
        memory_id: UUID,
        new_title: str,
        new_body: str,
        confidence: float,
    ) -> Any:
        return await self._curated.supersede(
            user_id=ctx.subject_user_id,
            old_id=memory_id,
            new_title=new_title,
            new_body=new_body,
            source="user_edit",
            confidence=confidence,
        )

    async def delete_curated(self, ctx: UseCaseContext, *, memory_id: UUID) -> bool:
        return await self._curated.delete(
            user_id=ctx.subject_user_id,
            memory_id=memory_id,
        )

    async def profile_signals(
        self, ctx: UseCaseContext, *, limit: int
    ) -> tuple[list[Any], list[Any]]:
        service = ProfileSignalService(memory_service=self._memory)
        signals = await service.list_unconsolidated_signals(
            user_id=ctx.subject_user_id,
            limit=limit,
        )
        candidates = await service.list_candidates_for_dream(
            user_id=ctx.subject_user_id,
        )
        return signals, candidates

    async def dream_status(self, ctx: UseCaseContext) -> dict[str, Any]:
        runner = await self._dream_runner_for_user(ctx.subject_user_id)
        gate = await runner.gate_check(user_id=ctx.subject_user_id)
        mode_id = await self._dream_mode_for_user(ctx.subject_user_id)
        mode = resolve_chat_model_mode(mode_id)
        pending_signal_count = await self._pending_signal_count(ctx.subject_user_id)
        last_consolidated_at = gate.last_consolidated_at
        next_eligible_at = (
            last_consolidated_at + timedelta(hours=int(self._settings.dream_min_hours))
            if last_consolidated_at is not None
            else None
        )
        return {
            "enabled": bool(self._settings.dream_enabled),
            "mode": mode,
            "runner": runner,
            "gate": gate,
            "pending_signal_count": pending_signal_count,
            "next_eligible_at": next_eligible_at,
        }

    async def update_dream_preferences(
        self, ctx: UseCaseContext, *, mode_id: str
    ) -> dict[str, Any]:
        mode = resolve_chat_model_mode(mode_id)
        setter = getattr(self._memory, "upsert_user_dream_preferences", None)
        if setter is None:
            raise RuntimeError(
                "Memory service is unavailable; cannot persist Dream preferences."
            )
        await setter(
            ctx.subject_user_id,
            {
                "mode": mode.id,
                "provider": mode.provider.value,
                "provider_model": mode.provider_model,
            },
        )
        return {"mode": mode}

    async def create_dream_run(
        self,
        ctx: UseCaseContext,
        *,
        force: bool,
        retry_of_run_id: UUID | None,
    ) -> Any:
        return await self._require_dream_jobs().create_run(
            user_id=ctx.subject_user_id,
            force=force,
            trigger="manual",
            retry_of_run_id=retry_of_run_id,
        )

    async def execute_dream_run(
        self,
        ctx: UseCaseContext,
        *,
        force: bool,
        retry_of_run_id: UUID | None,
    ) -> Any:
        return await self._require_dream_jobs().execute_run(
            user_id=ctx.subject_user_id,
            force=force,
            trigger="manual",
            retry_of_run_id=retry_of_run_id,
        )

    async def list_dream_runs(
        self,
        ctx: UseCaseContext,
        *,
        limit: int,
        status: str | None,
        active_statuses: set[str] | frozenset[str],
    ) -> list[Any]:
        service = self._require_dream_jobs()
        if status == "active":
            grouped = [
                run
                for active_status in sorted(active_statuses)
                for run in await service.list_runs(
                    user_id=ctx.subject_user_id,
                    limit=limit,
                    status=active_status,
                )
            ]
            return sorted(grouped, key=lambda run: run.created_at, reverse=True)[:limit]
        return await service.list_runs(
            user_id=ctx.subject_user_id,
            limit=limit,
            status=status,
        )

    async def read_dream_run(self, ctx: UseCaseContext, run_id: UUID) -> Any | None:
        run = await self._require_dream_jobs().read_run(run_id)
        if run is None or run.user_id != ctx.subject_user_id:
            return None
        return run

    async def dream_run_evidence(
        self,
        ctx: UseCaseContext,
        *,
        run_id: UUID,
    ) -> dict[str, Any] | None:
        service = self._require_dream_jobs()
        run = await service.read_run(run_id)
        if run is None or run.user_id != ctx.subject_user_id:
            return None

        events = await service.list_events(run_id)
        input_transaction_payloads, input_session_payloads = _event_input_evidence(
            events
        )
        transactions = [
            item
            for item in (
                _dream_input_transaction_item(payload)
                for payload in input_transaction_payloads
            )
            if item is not None
        ]
        sessions = [
            item
            for item in (
                _dream_input_session_item(payload) for payload in input_session_payloads
            )
            if item is not None
        ]
        evidence_ids = _event_evidence_ids(events)
        if not evidence_ids:
            return {
                "run": run,
                "events": events,
                "signals": [],
                "transactions": transactions,
                "sessions": sessions,
            }

        signal_service = ProfileSignalService(memory_service=self._memory)
        signal_rows = await signal_service.list_by_ids(
            user_id=ctx.subject_user_id,
            ids=evidence_ids,
        )
        transaction_ids = _transaction_ids_from_signals(signal_rows)
        transaction_rows = await _dream_transaction_evidence_rows(
            user_id=ctx.subject_user_id,
            transaction_ids=transaction_ids,
        )
        session_rows = await self._dream_session_evidence_rows(
            user_id=ctx.subject_user_id,
            signals=signal_rows,
        )
        signal_ids_by_transaction, signal_ids_by_session = _signal_id_indexes(
            signal_rows
        )

        existing_transaction_ids = {item["id"] for item in transactions}
        transactions.extend(
            item
            for item in [
                {
                    "id": str(row["id"]),
                    "description": row["description"] or "",
                    "amount": row["amount"],
                    "currency": row["currency"],
                    "type": row["type"],
                    "date": row["date"],
                    "account": row["account"],
                    "category": row["category"],
                    "tags": row["tags"] or [],
                    "source_signal_ids": signal_ids_by_transaction.get(
                        str(row["id"]), []
                    ),
                }
                for row in transaction_rows
            ]
            if item["id"] not in existing_transaction_ids
        )
        existing_session_keys = {
            (item["session_id"], item["interaction_id"]) for item in sessions
        }
        sessions.extend(
            item
            for item in [
                {
                    "session_id": row["session_id"],
                    "interaction_id": row["interaction_id"],
                    "title": row["title"],
                    "query": row["query"],
                    "response_summary": row["response_summary"],
                    "created_at": row["created_at"],
                    "source_signal_ids": signal_ids_by_session.get(
                        (row["session_id"], row["interaction_id"]),
                        signal_ids_by_session.get((row["session_id"], None), []),
                    ),
                }
                for row in session_rows
            ]
            if (item["session_id"], item["interaction_id"]) not in existing_session_keys
        )
        return {
            "run": run,
            "events": events,
            "signals": signal_rows,
            "transactions": transactions,
            "sessions": sessions,
        }

    async def cancel_dream_run(
        self,
        ctx: UseCaseContext,
        *,
        run_id: UUID,
        reason: str | None,
    ) -> Any | None:
        if await self.read_dream_run(ctx, run_id) is None:
            return None
        return await self._require_dream_jobs().request_cancel(run_id, reason=reason)

    async def stream_dream_run_events(
        self,
        ctx: UseCaseContext,
        *,
        run_id: UUID,
        after_seq: int,
    ) -> Any | None:
        if await self.read_dream_run(ctx, run_id) is None:
            return None
        return self._require_dream_jobs().stream_events(run_id, after_seq=after_seq)

    async def _dream_mode_for_user(self, user_id: str) -> str:
        getter = getattr(self._memory, "get_user_dream_preferences", None)
        if getter is None:
            return coerce_chat_model_mode_id(None)
        payload = await getter(user_id)
        if not isinstance(payload, dict):
            return coerce_chat_model_mode_id(None)
        return coerce_chat_model_mode_id(payload.get("mode") or payload.get("model"))

    async def _dream_runner_for_user(self, user_id: str) -> Any:
        service = self._require_dream_jobs()
        builder = getattr(service, "build_runner_for_user", None)
        if builder is not None:
            return await builder(user_id=user_id)
        mode = resolve_chat_model_mode(await self._dream_mode_for_user(user_id))
        try:
            return service._build_runner(
                provider=mode.provider,
                provider_model=mode.provider_model,
            )
        except TypeError:
            return service._build_runner()

    async def _pending_signal_count(self, user_id: str) -> int:
        async with self._memory._connection() as conn:
            return int(
                await conn.fetchval(
                    """
                    SELECT COUNT(*)
                    FROM rag_profile_signals
                    WHERE user_id = $1 AND consolidated_at IS NULL
                    """,
                    user_id,
                )
                or 0
            )

    async def _dream_session_evidence_rows(
        self,
        *,
        user_id: str,
        signals: list[Any],
    ) -> list[Any]:
        session_pairs = [
            pair
            for pair in (_signal_session_key(signal) for signal in signals)
            if pair[0]
        ]
        session_ids = sorted({pair[0] for pair in session_pairs if pair[0]})
        interaction_ids = sorted({pair[1] for pair in session_pairs if pair[1]})
        if not session_ids:
            return []
        async with self._memory._connection() as conn:
            return await conn.fetch(
                """
                SELECT c.session_id, c.id AS interaction_id, c.query,
                       c.response_summary, c.created_at, meta.title
                FROM rag_conversations AS c
                LEFT JOIN rag_session_meta AS meta
                  ON meta.session_id = c.session_id
                WHERE c.session_id = ANY($1::text[])
                  AND (
                    cardinality($2::text[]) = 0
                    OR c.id = ANY($2::text[])
                  )
                  AND COALESCE(c.user_id, $3) = $3
                ORDER BY c.created_at DESC
                """,
                session_ids,
                interaction_ids,
                user_id,
            )

    def _require_dream_jobs(self) -> Any:
        if self._dream_jobs is None:
            raise RuntimeError("dream job service unavailable")
        return self._dream_jobs


def dream_mode_options() -> list[str]:
    return chat_model_mode_ids()


def coerce_dream_mode_id(raw_mode: str | None) -> str:
    return coerce_chat_model_mode_id(raw_mode)


def _event_evidence_ids(events: list[Any]) -> list[UUID]:
    seen: set[UUID] = set()
    out: list[UUID] = []
    for event in events:
        raw_ids = event.payload.get("evidence_ids")
        if not isinstance(raw_ids, list):
            continue
        for raw in raw_ids:
            try:
                evidence_id = raw if isinstance(raw, UUID) else UUID(str(raw))
            except (TypeError, ValueError):
                continue
            if evidence_id in seen:
                continue
            seen.add(evidence_id)
            out.append(evidence_id)
    return out


def _event_input_evidence(
    events: list[Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    for event in reversed(events):
        if event.event != "input_evidence_loaded":
            continue
        payload = event.payload if isinstance(event.payload, dict) else {}
        transactions = payload.get("transactions")
        sessions = payload.get("sessions")
        return (
            [item for item in transactions if isinstance(item, dict)]
            if isinstance(transactions, list)
            else [],
            [item for item in sessions if isinstance(item, dict)]
            if isinstance(sessions, list)
            else [],
        )
    return [], []


def _dream_input_transaction_item(item: dict[str, Any]) -> dict[str, Any] | None:
    raw_id = item.get("id")
    if raw_id is None:
        return None
    tags = item.get("tags")
    return {
        "id": str(raw_id),
        "description": str(item.get("description") or raw_id),
        "amount": str(item["amount"]) if item.get("amount") is not None else None,
        "currency": str(item["currency"]) if item.get("currency") is not None else None,
        "type": str(item["type"]) if item.get("type") is not None else None,
        "date": item.get("date"),
        "account": str(item["account"]) if item.get("account") is not None else None,
        "category": str(item["category"]) if item.get("category") is not None else None,
        "tags": [str(tag) for tag in tags] if isinstance(tags, list) else [],
        "source_signal_ids": [],
    }


def _dream_input_session_item(item: dict[str, Any]) -> dict[str, Any] | None:
    session_id = item.get("session_id")
    if not isinstance(session_id, str) or not session_id.strip():
        return None
    return {
        "session_id": session_id,
        "interaction_id": (
            str(item["interaction_id"])
            if item.get("interaction_id") is not None
            else None
        ),
        "title": str(item["title"]) if item.get("title") is not None else None,
        "query": str(item["query"]) if item.get("query") is not None else None,
        "response_summary": (
            str(item["response_summary"])
            if item.get("response_summary") is not None
            else None
        ),
        "created_at": item.get("created_at"),
        "source_signal_ids": [],
    }


def _signal_session_key(signal: Any) -> tuple[str | None, str | None]:
    metadata = signal.metadata
    if not isinstance(metadata, dict):
        metadata = {}
    session_id = metadata.get("session_id")
    interaction_id = metadata.get("interaction_id")
    if not isinstance(session_id, str) or not session_id.strip():
        source_id = signal.source_id
        if isinstance(source_id, str) and ":" in source_id:
            session_id, interaction_id = source_id.split(":", 1)
    normalized_session_id = (
        session_id.strip()
        if isinstance(session_id, str) and session_id.strip()
        else None
    )
    normalized_interaction_id = (
        interaction_id.strip()
        if isinstance(interaction_id, str) and interaction_id.strip()
        else None
    )
    return (normalized_session_id, normalized_interaction_id)


async def _dream_transaction_evidence_rows(
    *,
    user_id: str,
    transaction_ids: list[UUID],
) -> list[dict[str, Any]]:
    if not transaction_ids:
        return []

    async with session_scope() as session:
        stmt = (
            select(TransactionModel, AccountModel.name, CategoryModel.name)
            .outerjoin(AccountModel, AccountModel.id == TransactionModel.account_id)
            .outerjoin(CategoryModel, CategoryModel.id == TransactionModel.category_id)
            .join(LedgerModel, LedgerModel.id == TransactionModel.ledger_id)
            .where(
                TransactionModel.id.in_(transaction_ids),
                LedgerModel.owner_user_id == user_id,
            )
            .order_by(TransactionModel.date.desc(), TransactionModel.created_at.desc())
        )
        rows = (await session.execute(stmt)).all()

    return [
        {
            "id": tx.id,
            "description": tx.description,
            "amount": str(tx.amount) if tx.amount is not None else None,
            "currency": tx.currency,
            "type": tx.type,
            "date": tx.date.isoformat() if tx.date is not None else None,
            "account": account_name,
            "category": category_name,
            "tags": tx.tags or [],
        }
        for tx, account_name, category_name in rows
    ]


def _transaction_ids_from_signals(signals: list[Any]) -> list[UUID]:
    transaction_ids: list[UUID] = []
    for signal in signals:
        if signal.source_kind != "transaction":
            continue
        try:
            transaction_ids.append(UUID(str(signal.source_id)))
        except (TypeError, ValueError):
            continue
    return transaction_ids


def _signal_id_indexes(
    signals: list[Any],
) -> tuple[dict[str, list[UUID]], dict[tuple[str, str | None], list[UUID]]]:
    signal_ids_by_transaction: dict[str, list[UUID]] = {}
    signal_ids_by_session: dict[tuple[str, str | None], list[UUID]] = {}
    for signal in signals:
        signal_id = signal.id
        if not isinstance(signal_id, UUID):
            continue
        if signal.source_kind == "transaction":
            signal_ids_by_transaction.setdefault(str(signal.source_id), []).append(
                signal_id
            )
        elif signal.source_kind == "session":
            session_id, interaction_id = _signal_session_key(signal)
            if session_id:
                signal_ids_by_session.setdefault(
                    (session_id, interaction_id), []
                ).append(signal_id)
    return signal_ids_by_transaction, signal_ids_by_session
