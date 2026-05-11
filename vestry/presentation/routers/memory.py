"""Current-user curated memory and Dream routes."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from vestry.infrastructure.rag.dream_profile import (
    DreamProfileConflictError,
    DreamProfileService,
)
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
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers.admin import (
    _curated_to_item,
    _profile_candidate_to_item,
    _profile_signal_to_item,
    _require_curated_enabled,
    _require_dream_enabled,
    _require_dream_job_service,
    _require_services,
    _settings,
    _track_admin_background_task,
)
from vestry.presentation.schemas.admin import (
    CreateCuratedRequest,
    CreateCuratedResponse,
    CuratedMemoryListResponse,
    DreamPreferencesUpdateRequest,
    DreamPreferencesUpdateResponse,
    DreamProfilePatchRequest,
    DreamProfileResponse,
    DreamRunCancelResponse,
    DreamRunCreateResponse,
    DreamRunEvidenceResponse,
    DreamRunEvidenceSessionItem,
    DreamRunEvidenceTransactionItem,
    DreamRunListResponse,
    DreamRunStatusResponse,
    DreamStatusResponse,
    EditCuratedRequest,
    EditCuratedResponse,
    ProfileSignalsAuditResponse,
)
from vestry.runtime.dream_jobs import ACTIVE_DREAM_RUN_STATUSES

router = APIRouter(prefix="/memory", tags=["Memory"])


def _dream_profile_to_response(profile) -> DreamProfileResponse:
    return DreamProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        title=profile.title,
        current_revision_id=profile.current_revision_id,
        exists=profile.exists,
        sections=profile.sections,
        rendered_markdown=profile.rendered_markdown,
        source=profile.source,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


async def _dream_mode_for_user(memory, actor: str) -> str:
    getter = getattr(memory, "get_user_dream_preferences", None)
    if getter is None:
        return coerce_chat_model_mode_id(None)
    payload = await getter(actor)
    if not isinstance(payload, dict):
        return coerce_chat_model_mode_id(None)
    return coerce_chat_model_mode_id(payload.get("mode") or payload.get("model"))


async def _dream_runner_for_user(service, memory, actor: str):
    builder = getattr(service, "build_runner_for_user", None)
    if builder is not None:
        return await builder(user_id=actor)
    mode = resolve_chat_model_mode(await _dream_mode_for_user(memory, actor))
    try:
        return service._build_runner(
            provider=mode.provider,
            provider_model=mode.provider_model,
        )
    except TypeError:
        return service._build_runner()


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


def _event_evidence_ids(events) -> list[UUID]:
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


def _event_input_evidence(events) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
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


def _dream_input_transaction_item(
    item: dict[str, Any],
) -> DreamRunEvidenceTransactionItem | None:
    raw_id = item.get("id")
    if raw_id is None:
        return None
    tags = item.get("tags")
    return DreamRunEvidenceTransactionItem(
        id=str(raw_id),
        description=str(item.get("description") or raw_id),
        amount=str(item["amount"]) if item.get("amount") is not None else None,
        currency=str(item["currency"]) if item.get("currency") is not None else None,
        type=str(item["type"]) if item.get("type") is not None else None,
        date=item.get("date"),
        account=str(item["account"]) if item.get("account") is not None else None,
        category=str(item["category"]) if item.get("category") is not None else None,
        tags=[str(tag) for tag in tags] if isinstance(tags, list) else [],
        source_signal_ids=[],
    )


def _dream_input_session_item(
    item: dict[str, Any],
) -> DreamRunEvidenceSessionItem | None:
    session_id = item.get("session_id")
    if not isinstance(session_id, str) or not session_id.strip():
        return None
    return DreamRunEvidenceSessionItem(
        session_id=session_id,
        interaction_id=(
            str(item["interaction_id"])
            if item.get("interaction_id") is not None
            else None
        ),
        title=str(item["title"]) if item.get("title") is not None else None,
        query=str(item["query"]) if item.get("query") is not None else None,
        response_summary=(
            str(item["response_summary"])
            if item.get("response_summary") is not None
            else None
        ),
        created_at=item.get("created_at"),
        source_signal_ids=[],
    )


def _signal_session_key(signal) -> tuple[str | None, str | None]:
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


@router.get("/curated", response_model=CuratedMemoryListResponse)
async def list_curated_memory(
    current_user: CurrentUser = Depends(get_current_user),
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> CuratedMemoryListResponse:
    _require_curated_enabled()
    curated, _memory = _require_services()
    rows = await curated.list_for_user(
        user_id=current_user.actor,
        memory_type=memory_type,
        limit=limit,
    )
    return CuratedMemoryListResponse(
        user_id=current_user.actor,
        memory_type=memory_type,
        count=len(rows),
        memories=[_curated_to_item(row) for row in rows],
    )


@router.get("/dream/profile", response_model=DreamProfileResponse)
async def get_dream_profile(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    _require_curated_enabled()
    _curated, memory = _require_services()
    service = DreamProfileService(memory_service=memory)
    profile = await service.get_current(user_id=current_user.actor)
    return _dream_profile_to_response(profile)


@router.patch("/dream/profile", response_model=DreamProfileResponse)
async def patch_dream_profile(
    body: DreamProfilePatchRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    _require_curated_enabled()
    _curated, memory = _require_services()
    service = DreamProfileService(memory_service=memory)
    try:
        profile = await service.apply_user_patches(
            user_id=current_user.actor,
            title=body.title,
            base_revision_id=body.base_revision_id,
            patches=[patch.model_dump() for patch in body.patches],
        )
    except DreamProfileConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _dream_profile_to_response(profile)


@router.post("/curated", response_model=CreateCuratedResponse)
async def create_curated_memory(
    body: CreateCuratedRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> CreateCuratedResponse:
    _require_curated_enabled()
    curated, _memory = _require_services()
    memory = await curated.write(
        user_id=current_user.actor,
        memory_type=body.memory_type,
        title=body.title,
        body=body.body,
        source="user_edit",
        source_session_id=body.source_session_id,
        confidence=body.confidence,
    )
    return CreateCuratedResponse(memory=_curated_to_item(memory))


@router.patch("/curated/{memory_id}", response_model=EditCuratedResponse)
async def edit_curated_memory(
    memory_id: UUID,
    body: EditCuratedRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> EditCuratedResponse:
    _require_curated_enabled()
    curated, _memory = _require_services()
    try:
        memory = await curated.supersede(
            user_id=current_user.actor,
            old_id=memory_id,
            new_title=body.new_title,
            new_body=body.new_body,
            source="user_edit",
            confidence=body.confidence or 0.8,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EditCuratedResponse(old_id=memory_id, new=_curated_to_item(memory))


@router.delete("/curated/{memory_id}")
async def delete_curated_memory(
    memory_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    force: bool = Query(default=False),
) -> dict[str, object]:
    _require_curated_enabled()
    del force  # user-owned deletes currently have no protected-force path
    curated, _memory = _require_services()
    deleted = await curated.delete(user_id=current_user.actor, memory_id=memory_id)
    return {"deleted": deleted, "memory_id": str(memory_id)}


@router.get("/profile-signals", response_model=ProfileSignalsAuditResponse)
async def list_profile_signals(
    current_user: CurrentUser = Depends(get_current_user),
    limit: int = Query(default=200, ge=1, le=1000),
) -> ProfileSignalsAuditResponse:
    _require_curated_enabled()
    _curated, memory = _require_services()
    service = ProfileSignalService(memory_service=memory)
    signals = await service.list_unconsolidated_signals(
        user_id=current_user.actor,
        limit=limit,
    )
    candidates = await service.list_candidates_for_dream(user_id=current_user.actor)
    return ProfileSignalsAuditResponse(
        user_id=current_user.actor,
        signals=[_profile_signal_to_item(signal) for signal in signals],
        candidates=[_profile_candidate_to_item(candidate) for candidate in candidates],
    )


@router.get("/dream/status", response_model=DreamStatusResponse)
async def get_dream_status(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamStatusResponse:
    """Return current-user Dream scheduler and gate state.

    This endpoint is intentionally read-only and does not require Dream to
    be enabled. The UI can render a disabled state without treating disabled
    Dream as an exceptional condition.
    """
    _require_curated_enabled()
    _curated, memory = _require_services()
    service = _require_dream_job_service()
    mode_id = await _dream_mode_for_user(memory, current_user.actor)
    mode = resolve_chat_model_mode(mode_id)
    runner = await _dream_runner_for_user(service, memory, current_user.actor)

    gate = await runner.gate_check(user_id=current_user.actor)
    pending_signal_count = 0
    async with memory._connection() as conn:
        pending_signal_count = int(
            await conn.fetchval(
                """
                SELECT COUNT(*)
                FROM rag_profile_signals
                WHERE user_id = $1 AND consolidated_at IS NULL
                """,
                current_user.actor,
            )
            or 0
        )

    last_consolidated_at = gate.last_consolidated_at
    next_eligible_at = (
        last_consolidated_at + timedelta(hours=int(_settings.dream_min_hours))
        if last_consolidated_at is not None
        else None
    )
    gate_status = gate.status if _settings.dream_enabled else "disabled"

    return DreamStatusResponse(
        user_id=current_user.actor,
        enabled=bool(_settings.dream_enabled),
        mode=mode.id,
        mode_options=chat_model_mode_ids(),
        provider=mode.provider.value,
        provider_model=mode.provider_model,
        model=getattr(runner, "model", None),
        min_hours=int(_settings.dream_min_hours),
        min_sessions=int(_settings.dream_min_sessions),
        loop_interval_seconds=int(_settings.dream_loop_interval_seconds),
        last_consolidated_at=last_consolidated_at,
        next_eligible_at=next_eligible_at,
        gate_status=gate_status,
        gate_detail=gate.detail,
        sessions_since_last=gate.sessions_since_last,
        inventory_size=gate.inventory_size,
        profile_candidate_count=gate.profile_candidate_count,
        pending_signal_count=pending_signal_count,
        pending_candidate_count=gate.profile_candidate_count,
    )


@router.patch("/dream/status", response_model=DreamPreferencesUpdateResponse)
async def update_dream_preferences(
    body: DreamPreferencesUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamPreferencesUpdateResponse:
    _require_curated_enabled()
    _curated, memory = _require_services()
    raw_mode = body.mode or body.model
    mode_id = raw_mode.strip() if isinstance(raw_mode, str) else ""
    if mode_id not in chat_model_mode_ids():
        raise HTTPException(status_code=422, detail="unsupported Dream mode")
    mode = resolve_chat_model_mode(mode_id)
    setter = getattr(memory, "upsert_user_dream_preferences", None)
    if setter is None:
        raise HTTPException(
            status_code=503,
            detail="Memory service is unavailable; cannot persist Dream preferences.",
        )
    await setter(
        current_user.actor,
        {
            "mode": mode.id,
            "provider": mode.provider.value,
            "provider_model": mode.provider_model,
        },
    )
    return DreamPreferencesUpdateResponse(
        user_id=current_user.actor,
        mode=mode.id,
        mode_options=chat_model_mode_ids(),
        provider=mode.provider.value,
        provider_model=mode.provider_model,
        model=mode.provider_model,
    )


@router.post("/dream/runs", response_model=DreamRunCreateResponse)
async def create_dream_run(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    force: bool = Query(default=False),
    retry_of_run_id: UUID | None = Query(default=None),
) -> DreamRunCreateResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.create_run(
        user_id=current_user.actor,
        force=force,
        trigger="manual",
        retry_of_run_id=retry_of_run_id,
    )
    task = asyncio.create_task(
        service.execute_run(
            user_id=current_user.actor,
            force=force,
            trigger="manual",
            retry_of_run_id=retry_of_run_id,
        )
    )
    _track_admin_background_task(request, task)
    return DreamRunCreateResponse(run=run)


@router.get("/dream/runs", response_model=DreamRunListResponse)
async def list_dream_runs(
    current_user: CurrentUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
) -> DreamRunListResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    if status == "active":
        grouped = [
            run
            for active_status in sorted(ACTIVE_DREAM_RUN_STATUSES)
            for run in await service.list_runs(
                user_id=current_user.actor,
                limit=limit,
                status=active_status,
            )
        ]
        runs = sorted(grouped, key=lambda run: run.created_at, reverse=True)[:limit]
    else:
        runs = await service.list_runs(
            user_id=current_user.actor,
            limit=limit,
            status=status,
        )
    return DreamRunListResponse(user_id=current_user.actor, count=len(runs), runs=runs)


@router.get("/dream/runs/{run_id}", response_model=DreamRunStatusResponse)
async def get_dream_run(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamRunStatusResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None or run.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")
    return DreamRunStatusResponse(run=run)


@router.get("/dream/runs/{run_id}/evidence", response_model=DreamRunEvidenceResponse)
async def get_dream_run_evidence(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamRunEvidenceResponse:
    _require_dream_enabled()
    _curated, memory = _require_services()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None or run.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")

    events = await service.list_events(run_id)
    input_transaction_payloads, input_session_payloads = _event_input_evidence(events)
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
        return DreamRunEvidenceResponse(
            run=run,
            events=events,
            transactions=transactions,
            sessions=sessions,
        )

    signal_service = ProfileSignalService(memory_service=memory)
    signal_rows = await signal_service.list_by_ids(
        user_id=current_user.actor,
        ids=evidence_ids,
    )

    transaction_ids: list[UUID] = []
    for signal in signal_rows:
        if signal.source_kind != "transaction":
            continue
        try:
            transaction_ids.append(UUID(str(signal.source_id)))
        except (TypeError, ValueError):
            continue
    transaction_rows = await _dream_transaction_evidence_rows(
        user_id=current_user.actor,
        transaction_ids=transaction_ids,
    )

    session_pairs = [
        pair
        for pair in (_signal_session_key(signal) for signal in signal_rows)
        if pair[0] is not None
    ]
    session_ids = sorted({pair[0] for pair in session_pairs if pair[0]})
    interaction_ids = sorted({pair[1] for pair in session_pairs if pair[1]})
    session_rows = []
    if session_ids:
        async with memory._connection() as conn:
            session_rows = await conn.fetch(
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
                current_user.actor,
            )

    signals = [_profile_signal_to_item(row) for row in signal_rows]

    signal_ids_by_transaction: dict[str, list[UUID]] = {}
    signal_ids_by_session: dict[tuple[str, str | None], list[UUID]] = {}
    for signal in signal_rows:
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
                key = (session_id, interaction_id)
                signal_ids_by_session.setdefault(key, []).append(signal_id)

    existing_transaction_ids = {item.id for item in transactions}
    transactions.extend(
        item
        for item in [
            DreamRunEvidenceTransactionItem(
                id=str(row["id"]),
                description=row["description"] or "",
                amount=row["amount"],
                currency=row["currency"],
                type=row["type"],
                date=row["date"],
                account=row["account"],
                category=row["category"],
                tags=row["tags"] or [],
                source_signal_ids=signal_ids_by_transaction.get(str(row["id"]), []),
            )
            for row in transaction_rows
        ]
        if item.id not in existing_transaction_ids
    )
    existing_session_keys = {
        (item.session_id, item.interaction_id) for item in sessions
    }
    sessions.extend(
        item
        for item in [
            DreamRunEvidenceSessionItem(
                session_id=row["session_id"],
                interaction_id=row["interaction_id"],
                title=row["title"],
                query=row["query"],
                response_summary=row["response_summary"],
                created_at=row["created_at"],
                source_signal_ids=signal_ids_by_session.get(
                    (row["session_id"], row["interaction_id"]),
                    signal_ids_by_session.get((row["session_id"], None), []),
                ),
            )
            for row in session_rows
        ]
        if (item.session_id, item.interaction_id) not in existing_session_keys
    )

    return DreamRunEvidenceResponse(
        run=run,
        events=events,
        signals=signals,
        transactions=transactions,
        sessions=sessions,
    )


@router.post("/dream/runs/{run_id}/cancel", response_model=DreamRunCancelResponse)
async def cancel_dream_run(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    reason: str | None = Query(default=None),
) -> DreamRunCancelResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    existing = await service.read_run(run_id)
    if existing is None or existing.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")
    run = await service.request_cancel(run_id, reason=reason)
    return DreamRunCancelResponse(run=run)


@router.get("/dream/runs/{run_id}/events", response_class=StreamingResponse)
async def stream_dream_run_events(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    after_seq: int = Query(default=0, ge=0),
) -> StreamingResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None or run.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")

    async def generate():
        async for event in service.stream_events(run_id, after_seq=after_seq):
            yield "event: dream_run_event\n" f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
