"""Current-user knowledge wiki and memory lifecycle routes."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.runtime_store.dream_profile import DreamProfileConflictError
from vestry.memories import wiki
from vestry.memories.contracts import (
    ListArguments,
    ListOutput,
    ReadArguments,
    ReadOutput,
)
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.auth import require_user_write_header
from vestry.presentation.dependencies.memory import (
    get_dream_profile_facade,
)
from vestry.presentation.schemas.admin import (
    DreamProfileComparisonResponse,
    DreamProfileEvaluationResponse,
    DreamProfileReadStateUpdate,
    DreamProfileResponse,
    DreamProfileSnapshotResponse,
    DreamProfileStatusResponse,
    DreamProfileWriteRequest,
)

router = APIRouter(prefix="/memory", tags=["Memory"])


@router.get("/knowledge", response_model=wiki.WikiCatalog)
def memory_knowledge(current_user: CurrentUser = Depends(get_current_user)):
    from vestry.presentation.dependencies.providers import get_memories

    service = get_memories()
    root = service.files(str(current_user.id)).root
    items = wiki.pages(root)
    status = service.store(str(current_user.id)).status()
    organization = service.organization(str(current_user.id))
    job = next((row for row in status["jobs"] if row["job_key"] == "global"), None)
    migration = (root / "rollout_summaries").exists()
    state = "ready" if items else "empty"
    if migration:
        state = "migration_needed"
    if (
        organization
        and organization.stage in {"preparing", "organizing", "reviewing", "publishing"}
    ) or (job and job["status"] == "running"):
        state = "updating"
    elif organization and organization.stage == "queued":
        state = "waiting"
    elif (organization and organization.stage in {"failed", "cancelled"}) or (
        job and job.get("last_error")
    ):
        state = "failed"
    elif job and job["status"] == "pending":
        state = "waiting"
    return wiki.WikiCatalog(
        pages=items,
        state=state,
        updated_at=max((p.updated_at for p in items), default=None),
        organization=organization,
        **wiki.preferences(root).model_dump(),
    )


@router.put(
    "/knowledge/preferences",
    response_model=wiki.WikiPreferences,
    dependencies=[Depends(require_user_write_header)],
)
async def update_memory_preferences(
    request: wiki.WikiPreferences, current_user: CurrentUser = Depends(get_current_user)
):
    from vestry.presentation.dependencies.providers import get_memories

    return await get_memories().edit_page(
        str(current_user.id), None, preferences=request
    )


@router.post(
    "/knowledge/rebuild",
    status_code=202,
    response_model=wiki.WikiOrganization,
    dependencies=[Depends(require_user_write_header)],
)
async def rebuild_memory_knowledge(
    current_user: CurrentUser = Depends(get_current_user),
):
    from vestry.presentation.dependencies.providers import get_memories

    service = get_memories()
    user_id = str(current_user.id)
    service.start_organization(user_id)
    return service.organization(user_id)


@router.post(
    "/knowledge",
    response_model=wiki.WikiPage,
    dependencies=[Depends(require_user_write_header)],
)
async def create_memory_page(
    request: wiki.WikiWrite, current_user: CurrentUser = Depends(get_current_user)
):
    return await _write_memory_page(current_user, request)


@router.put(
    "/knowledge/{page_id:path}",
    response_model=wiki.WikiPage,
    dependencies=[Depends(require_user_write_header)],
)
async def update_memory_page(
    page_id: str,
    request: wiki.WikiWrite,
    current_user: CurrentUser = Depends(get_current_user),
):
    return await _write_memory_page(current_user, request, page_id)


async def _write_memory_page(current_user, request, page_id=None):
    from vestry.presentation.dependencies.providers import get_memories

    try:
        return await get_memories().edit_page(
            str(current_user.id), request, page_id=page_id
        )
    except wiki.WikiConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete(
    "/knowledge/{page_id:path}",
    response_model=wiki.WikiDeletion,
    dependencies=[Depends(require_user_write_header)],
)
async def delete_memory_page(
    page_id: str, current_user: CurrentUser = Depends(get_current_user)
):
    from vestry.presentation.dependencies.providers import get_memories

    try:
        snapshot = await get_memories().edit_page(
            str(current_user.id), None, page_id=page_id
        )
    except wiki.WikiConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "deleted", "undo": snapshot}


@router.post(
    "/knowledge-restore",
    response_model=wiki.WikiPage,
    dependencies=[Depends(require_user_write_header)],
)
async def restore_memory_page(
    request: wiki.WikiRestore, current_user: CurrentUser = Depends(get_current_user)
):
    from vestry.presentation.dependencies.providers import get_memories

    try:
        return await get_memories().edit_page(
            str(current_user.id), None, restore=request
        )
    except wiki.WikiConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class MemoryModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["enabled", "disabled"]


class MemoryFileSource(BaseModel):
    thread_id: str
    title: str
    request: str
    created_at: datetime


class MemoryFileResponse(ReadOutput):
    source: MemoryFileSource | None = None


async def _memory_file_source(
    service, user_id: str, path: str
) -> MemoryFileSource | None:
    """Read provenance from committed chat history; never infer it from a slug."""
    if not path.startswith(("sessions/", "extensions/ad_hoc/notes/")):
        return None
    thread_id = turn_id = None
    async with service.runtime._connection() as connection:
        if path.startswith("sessions/"):
            header = await asyncio.to_thread(
                service.files(user_id).read, ReadArguments(path=path, max_lines=1)
            )
            thread_id = json.loads(header["content"])["payload"]["id"]
        elif path.startswith("extensions/ad_hoc/notes/"):
            filename = PurePosixPath(path).name
            rows = await connection.fetch(
                """SELECT call.thread_id, call.turn_id, call.payload
                FROM chat_protocol_records call
                WHERE call.user_id=$1 AND call.record_kind='context_marker'
                AND call.payload->'item'->>'effective_tool_name'
                    ='memories_add_ad_hoc_note'
                AND strpos(call.payload->'item'->>'arguments', $2)>0
                AND EXISTS (SELECT 1 FROM chat_protocol_records result
                    WHERE result.user_id=call.user_id
                    AND result.thread_id=call.thread_id
                    AND result.turn_id=call.turn_id AND result.record_kind='sidecar'
                    AND result.payload->>'method'='vestry/tool/result'
                    AND result.payload->'params'->>'status'='success'
                    AND result.payload->'params'->>'call_id'
                        =call.payload->'item'->>'call_id')
                ORDER BY call.created_at DESC""",
                user_id,
                filename,
            )
            for row in rows:
                item = json.loads(row["payload"])["item"]
                try:
                    arguments = json.loads(item["arguments"])
                except ValueError:
                    continue
                if arguments.get("filename") == filename:
                    thread_id, turn_id = row["thread_id"], row["turn_id"]
                    break
        if thread_id is None:
            return None
        row = await connection.fetchrow(
            """SELECT meta.title, record.payload, record.created_at
            FROM chat_protocol_records record JOIN rag_session_meta meta
            ON meta.user_id=record.user_id AND meta.session_id=record.thread_id
            WHERE record.user_id=$1 AND record.thread_id=$2
            AND ($3::text IS NULL OR record.turn_id=$3)
            AND record.record_kind='context_marker'
            AND record.payload->'item'->>'role'='user'
            ORDER BY record.sequence LIMIT 1""",
            user_id,
            thread_id,
            turn_id,
        )
    if row is None:
        return None
    from vestry.runtime.transcript_items import model_message_text

    request = model_message_text(json.loads(row["payload"])["item"]["content"])
    return MemoryFileSource(
        thread_id=thread_id,
        title=row["title"] or request,
        request=request,
        created_at=row["created_at"],
    )


@router.get("/files", response_model=ListOutput)
async def list_memory_files(
    current_user: CurrentUser = Depends(get_current_user),
    path: str | None = None,
    cursor: str | None = None,
    max_results: int = Query(default=20, ge=1, le=2000),
) -> dict:
    from vestry.presentation.dependencies.providers import get_memories

    try:
        return await get_memories().query(
            str(current_user.id),
            ListArguments(path=path, cursor=cursor, max_results=max_results),
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/file", response_model=MemoryFileResponse)
async def read_memory_file(
    path: str,
    current_user: CurrentUser = Depends(get_current_user),
    line_offset: int | None = Query(default=None, ge=1),
    max_lines: int | None = Query(default=None, ge=1),
) -> dict:
    from vestry.presentation.dependencies.providers import get_memories

    try:
        service = get_memories()
        result = await asyncio.to_thread(
            service.files(str(current_user.id)).read,
            ReadArguments(path=path, line_offset=line_offset, max_lines=max_lines),
        )
        source = await _memory_file_source(service, str(current_user.id), path)
        return {**result, "source": source}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/status")
async def memory_status(
    current_user: CurrentUser = Depends(get_current_user),
    min_consolidated_threads: int = Query(default=20, ge=1, le=4096),
) -> dict:
    from vestry.presentation.dependencies.providers import get_memories

    return await get_memories().readiness(
        str(current_user.id), min_consolidated_threads
    )


@router.put(
    "/threads/{thread_id}/mode", dependencies=[Depends(require_user_write_header)]
)
async def set_memory_mode(
    thread_id: UUID,
    body: MemoryModeRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    from vestry.presentation.dependencies.providers import get_memories

    if (
        not await get_memories()
        .history(str(current_user.id))
        .set_mode(str(thread_id), body.mode)
    ):
        raise HTTPException(status_code=404, detail="Thread not found")
    return {}


@router.post("/reset", dependencies=[Depends(require_user_write_header)])
async def reset_memories(current_user: CurrentUser = Depends(get_current_user)) -> dict:
    from vestry.presentation.dependencies.providers import get_memories

    await get_memories().reset(str(current_user.id))
    return {}


def _ctx(current_user: CurrentUser) -> UseCaseContext:
    return UseCaseContext.for_current_user(
        current_user.actor,
        surface="memory",
    )


def _dream_profile_to_response(profile) -> DreamProfileResponse:
    return DreamProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        title=profile.title,
        current_revision_id=profile.current_revision_id,
        current_revision_no=getattr(profile, "current_revision_no", None),
        exists=profile.exists,
        content_markdown=profile.content_markdown,
        source=profile.source,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def _dream_status_to_response(status) -> DreamProfileStatusResponse:
    return DreamProfileStatusResponse(
        exists=status.exists,
        current_revision_id=status.current_revision_id,
        current_revision_no=status.current_revision_no,
        last_seen_revision_id=status.last_seen_revision_id,
        last_seen_revision_no=status.last_seen_revision_no,
        has_unseen_changes=status.has_unseen_changes,
        updated_at=status.updated_at,
    )


def _dream_snapshot_to_response(snapshot) -> DreamProfileSnapshotResponse:
    return DreamProfileSnapshotResponse(
        revision_id=snapshot.revision_id,
        revision_no=snapshot.revision_no,
        title=snapshot.title,
        content_markdown=snapshot.content_markdown,
        source=snapshot.source,
        created_at=snapshot.created_at,
        evaluation_id=snapshot.evaluation_id,
        evaluation_decision=snapshot.evaluation_decision,
        automation_id=snapshot.automation_id,
        automation_run_id=snapshot.automation_run_id,
        automation_attempt_id=snapshot.automation_attempt_id,
    )


def _dream_evaluation_to_response(evaluation) -> DreamProfileEvaluationResponse:
    return DreamProfileEvaluationResponse(
        evaluation_id=evaluation.id,
        base_revision_id=evaluation.base_revision_id,
        base_revision_no=evaluation.base_revision_no,
        decision=evaluation.decision,
        status=evaluation.status,
        evaluated_claims=list(evaluation.evaluated_claims),
        conflicts=list(evaluation.conflicts),
        stale_claims=list(evaluation.stale_claims),
        evidence_refs=list(evaluation.evidence_refs),
        automation_id=evaluation.automation_id,
        automation_run_id=evaluation.automation_run_id,
        automation_attempt_id=evaluation.automation_attempt_id,
        committed_revision_id=evaluation.committed_revision_id,
        created_at=evaluation.created_at,
        committed_at=evaluation.committed_at,
    )


@router.get("/dream/profile", response_model=DreamProfileResponse)
async def get_dream_profile(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    profile = await get_dream_profile_facade().get_dream_profile(_ctx(current_user))
    return _dream_profile_to_response(profile)


@router.get("/dream/profile/status", response_model=DreamProfileStatusResponse)
async def get_dream_profile_status(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileStatusResponse:
    status = await get_dream_profile_facade().get_dream_profile_status(
        _ctx(current_user)
    )
    return _dream_status_to_response(status)


@router.put("/dream/profile/read-state", response_model=DreamProfileStatusResponse)
async def update_dream_profile_read_state(
    body: DreamProfileReadStateUpdate,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileStatusResponse:
    status = await get_dream_profile_facade().mark_dream_profile_seen(
        _ctx(current_user),
        revision_id=body.through_revision_id,
    )
    if status is None:
        raise HTTPException(status_code=404, detail="Dream profile revision not found")
    return _dream_status_to_response(status)


@router.get("/dream/profile/compare", response_model=DreamProfileComparisonResponse)
async def compare_dream_profile(
    head_revision_id: UUID,
    base_revision_id: UUID | None = None,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileComparisonResponse:
    comparison = await get_dream_profile_facade().compare_dream_profile(
        _ctx(current_user),
        head_revision_id=head_revision_id,
        base_revision_id=base_revision_id,
    )
    if comparison is None:
        raise HTTPException(
            status_code=404,
            detail="Dream profile comparison not found",
        )
    return DreamProfileComparisonResponse(
        base=_dream_snapshot_to_response(comparison.base),
        head=_dream_snapshot_to_response(comparison.head),
    )


@router.get(
    "/dream/profile/evaluations/{evaluation_id}",
    response_model=DreamProfileEvaluationResponse,
)
async def get_dream_profile_evaluation(
    evaluation_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileEvaluationResponse:
    evaluation = await get_dream_profile_facade().get_dream_profile_evaluation(
        _ctx(current_user),
        evaluation_id=evaluation_id,
    )
    if evaluation is None:
        raise HTTPException(
            status_code=404,
            detail="Dream profile evaluation not found",
        )
    return _dream_evaluation_to_response(evaluation)


@router.patch(
    "/dream/profile",
    response_model=DreamProfileResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def patch_dream_profile(
    body: DreamProfileWriteRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    try:
        profile = await get_dream_profile_facade().write_dream_profile(
            _ctx(current_user),
            title=body.title,
            base_revision_id=body.base_revision_id,
            content_markdown=body.content_markdown,
        )
    except DreamProfileConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _dream_profile_to_response(profile)


@router.get("/organization-history", response_model=list[wiki.WikiOrganizationHistory])
async def memory_organization_history(
    current_user: CurrentUser = Depends(get_current_user),
):
    from vestry.memories.publication import (
        organization_changes,
        published_revision_history,
    )
    from vestry.presentation.dependencies.providers import get_memories

    service = get_memories()
    user_id = current_user.actor
    records = await asyncio.to_thread(service.store(user_id).organization_history)
    root = service.home(user_id) / "memories"
    result = []
    for record in records:
        changes = await asyncio.to_thread(organization_changes, root, record["id"])
        result.append(wiki.WikiOrganizationHistory(**record, changes=changes))
    revisions = await asyncio.to_thread(published_revision_history, root)
    result.extend(wiki.WikiOrganizationHistory(**record) for record in revisions)
    return sorted(result, key=lambda record: record.started_at, reverse=True)[:30]


class MemoryTopicRevision(BaseModel):
    changes: list[str] = Field(default_factory=list)
    additions: int
    deletions: int
    commit: str
    occurred_at: int
    author: str
    message: str


class MemoryTopicHistory(BaseModel):
    head: str | None
    items: list[MemoryTopicRevision]
    next_offset: int | None


@router.get("/topic-history", response_model=MemoryTopicHistory)
async def memory_topic_history(
    page_id: str = Query(...),
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    head: str | None = Query(None, pattern=r"^[0-9a-f]{40}$"),
    current_user: CurrentUser = Depends(get_current_user),
):
    import subprocess

    from vestry.memories.publication import topic_revision_history
    from vestry.presentation.dependencies.providers import get_memories

    root = get_memories().home(current_user.actor) / "memories"
    try:
        return await asyncio.to_thread(
            topic_revision_history, root, page_id,
            offset=offset, limit=limit, head=head,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except subprocess.CalledProcessError as exc:
        raise HTTPException(404, "Memory history unavailable") from exc
