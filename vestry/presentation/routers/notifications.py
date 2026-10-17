"""Actor-owned notification inbox and explicit read acknowledgements."""

import asyncio
import subprocess
from datetime import UTC, date, datetime, time
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field

from vestry.memories.contracts import ReadOutput
from vestry.memories.wiki import WikiTopicChange
from vestry.notifications.store import Category, NotificationPage, NotificationStore
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.auth import require_user_write_header
from vestry.presentation.dependencies.providers import (
    get_market_data_engine,
    get_runtime_store,
)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class NotificationReadUpdate(BaseModel):
    ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=500)
    read: bool = True


class NotificationReadResult(BaseModel):
    success: bool = True
    unread_count: int


@router.get("", response_model=NotificationPage)
async def list_notifications(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    category: Annotated[list[Category] | None, Query()] = None,
    unread: bool = False,
    favorite: bool = False,
    show_snoozed: bool = False,
    before: Annotated[int | None, Query(gt=0)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    return await NotificationStore(get_runtime_store()).list_page(
        current_user.actor,
        category=category,
        unread=unread,
        before=before,
        limit=limit,
        favorite=favorite,
        show_snoozed=show_snoozed,
    )


@router.patch(
    "/read",
    response_model=NotificationReadResult,
    dependencies=[Depends(require_user_write_header)],
)
async def mark_notifications_read(
    request: NotificationReadUpdate,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    count = await NotificationStore(get_runtime_store()).mark_read(
        current_user.actor, request.ids, read=request.read
    )
    return NotificationReadResult(unread_count=count)


class NotificationStateUpdate(BaseModel):
    ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=500)
    favorite: bool | None = None
    snoozed_until: AwareDatetime | None = None
    delete: bool = False


@router.patch(
    "/state",
    response_model=NotificationReadResult,
    dependencies=[Depends(require_user_write_header)],
)
async def update_notifications(
    request: NotificationStateUpdate,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    changes = request.model_dump(exclude_unset=True, exclude={"ids", "delete"})
    if "favorite" in changes and changes["favorite"] is None:
        raise HTTPException(422, "Favorite must be true or false")
    if request.snoozed_until and request.snoozed_until <= datetime.now(UTC):
        raise HTTPException(422, "Choose a future time")
    if request.delete:
        changes["deleted_at"] = datetime.now(UTC)
    count = await NotificationStore(get_runtime_store()).update_state(
        current_user.actor, request.ids, changes
    )
    return NotificationReadResult(unread_count=count)


class NotificationNextCycle(BaseModel):
    at: datetime | None


@router.get("/{notification_id}/next-cycle", response_model=NotificationNextCycle)
async def notification_next_cycle(
    notification_id: int,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    from vestry.application.services.profiles import ProfileService
    from vestry.ledger.repositories.installment import LedgerInstallmentRepository
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    source = await NotificationStore(get_runtime_store()).source(
        current_user.actor, notification_id
    )
    if not source:
        raise HTTPException(404, "Notification not found")
    repos = {
        "subscription": LedgerSubscriptionRepository,
        "installment": LedgerInstallmentRepository,
    }
    repo = repos.get(source["category"])
    if not repo or not source["source_id"]:
        return NotificationNextCycle(at=None)
    item = await repo(
        owner_user_id=current_user.actor, market_data_provider=get_market_data_engine()
    ).get_by_id(source["source_id"])
    due = item.get("next_due_date") if item else None
    if not due:
        return NotificationNextCycle(at=None)
    timezone = await ProfileService().get_timezone(current_user.actor)
    at = datetime.combine(date.fromisoformat(str(due)), time(9), ZoneInfo(timezone))
    return NotificationNextCycle(at=at if at > datetime.now(UTC) else None)


@router.get("/{notification_id}/memory-changes", response_model=list[WikiTopicChange])
async def notification_memory_changes(
    notification_id: int,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    from vestry.memories.publication import published_revision_changes
    from vestry.presentation.dependencies.providers import get_memories

    key = await _memory_revision_key(notification_id, current_user.actor)
    root = get_memories().home(current_user.actor) / "memories"
    try:
        return await asyncio.to_thread(
            published_revision_changes,
            root,
            key.removeprefix("memory:"),
        )
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(
            status_code=404, detail="Memory revision unavailable"
        ) from exc


async def _memory_revision_key(notification_id: int, actor: str) -> str:
    async with get_runtime_store()._connection() as conn:
        key = await conn.fetchval(
            """SELECT event_key FROM memory.notifications
            WHERE user_id=$1 AND id=$2 AND category='memory' AND deleted_at IS NULL""",
            actor,
            notification_id,
        )
    if not key:
        raise HTTPException(status_code=404, detail="Memory notification not found")
    return key


@router.get("/{notification_id}/memory-source", response_model=ReadOutput)
async def notification_memory_source(
    notification_id: int,
    topic_id: str,
    citation: Annotated[int, Query(ge=1)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    from vestry.memories.publication import published_revision_source
    from vestry.presentation.dependencies.providers import get_memories

    key = await _memory_revision_key(notification_id, current_user.actor)
    root = get_memories().home(current_user.actor) / "memories"
    try:
        return await asyncio.to_thread(
            published_revision_source,
            root,
            key.removeprefix("memory:"),
            topic_id,
            citation,
        )
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(
            status_code=404, detail="Memory source unavailable"
        ) from exc
