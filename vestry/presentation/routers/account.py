"""Self-service reset for the authenticated local account."""

import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from vestry.application.admin.reset_account import AccountResetService
from vestry.config import get_settings
from vestry.presentation.dependencies.auth import (
    CurrentUser,
    get_current_user,
    require_user_write_header,
)

router = APIRouter(prefix="/account", tags=["Account"])


class AccountResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["RESET"]


def get_account_reset_service() -> AccountResetService:
    from vestry.ledger.db import session_scope
    from vestry.presentation.dependencies import get_session_manager
    from vestry.presentation.dependencies.providers import (
        get_analysis_workspace_service,
        get_automation_update_bus,
        get_chat_suggestion_service,
        get_memories,
    )

    settings = get_settings()
    home = os.environ.get("VESTRY_DATA_HOME")
    if not settings.is_local_app_runtime or not home:
        raise HTTPException(
            status_code=404, detail="Account reset is available in the desktop app."
        )
    manager = get_session_manager()
    if manager is None:
        raise HTTPException(status_code=503, detail="Chat runtime is not ready.")
    return AccountResetService(
        session_factory=session_scope,
        runtime_dsn=settings.runtime_dsn,
        home=Path(home),
        memories=get_memories(),
        suggestions=get_chat_suggestion_service(),
        sessions=manager,
        analysis=get_analysis_workspace_service(),
        presence=get_automation_update_bus(),
    )


@router.post(
    "/reset", status_code=204, dependencies=[Depends(require_user_write_header)]
)
async def reset_account(
    _body: AccountResetRequest,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AccountResetService, Depends(get_account_reset_service)],
) -> Response:
    from vestry.runtime.chat_turn_control import ChatTurnControlError

    try:
        await service.reset(user.actor)
    except ChatTurnControlError as exc:
        raise HTTPException(
            status_code=409, detail="Stop active chats before resetting your account."
        ) from exc
    return Response(status_code=204)
