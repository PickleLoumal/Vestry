"""Authenticated Messages installation, native scope and permission settings."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from vestry.plugins.messages.contracts import CATALOG
from vestry.plugins.messages.policy import MessagesError, MessagesPreferences
from vestry.plugins.messages.runtime import get_messages_service
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/plugins/messages", tags=["Messages Connection"])
User = Annotated[CurrentUser, Depends(get_current_user)]


class MessagesConnectionStatus(BaseModel):
    available: bool
    status: Literal[
        "ready", "not_installed", "permission_required", "unsupported", "unavailable"
    ]
    detail: str | None = None


class MessagesToolSummary(BaseModel):
    name: str
    description: str
    read_only: bool


class MessagesSettingsResponse(BaseModel):
    preferences: MessagesPreferences
    tools: list[MessagesToolSummary]


class MessagesChatSummary(BaseModel):
    chat_guid: str
    display_name: str


class MessagesChatsResponse(BaseModel):
    chats: list[MessagesChatSummary]


class MessagesApprovalPreview(BaseModel):
    operation: str
    session_id: str
    call_id: str
    chats: list[MessagesChatSummary]
    arguments: dict[str, Any]


class MessagesPermissionStatus(BaseModel):
    full_disk_access: bool
    contacts: Literal["granted", "denied", "restricted", "unavailable"]


class MessagesContactsPermissionStatus(BaseModel):
    status: Literal["granted", "denied", "restricted", "unavailable"]


def error(exc: MessagesError) -> HTTPException:
    status = 404 if exc.code == "messages_approval_not_found" else 409
    if exc.code in {
        "messages_read_denied",
        "messages_permission_required",
        "messages_tool_disabled",
    }:
        status = 403
    return HTTPException(
        status_code=status, detail={"code": exc.code, "message": exc.message}
    )


@router.get("", response_model=MessagesConnectionStatus)
def status(user: User):
    try:
        return get_messages_service().status(user.actor)
    except MessagesError as exc:
        raise error(exc) from None


@router.get("/settings", response_model=MessagesSettingsResponse)
def settings(user: User):
    try:
        return MessagesSettingsResponse(
            preferences=get_messages_service().preferences(user.actor),
            tools=[
                MessagesToolSummary(
                    name=tool.name,
                    description=tool.description,
                    read_only=not tool.write,
                )
                for tool in CATALOG
            ],
        )
    except MessagesError as exc:
        raise error(exc) from None


@router.put("/settings", response_model=MessagesPreferences)
def update_settings(payload: MessagesPreferences, user: User):
    try:
        return get_messages_service().set_preferences(user.actor, payload)
    except MessagesError as exc:
        raise error(exc) from None
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Unknown or invalid Messages preference"
        ) from None


@router.get("/chats", response_model=MessagesChatsResponse)
def chats(user: User, query: str = ""):
    try:
        return get_messages_service().search_chats(user.actor, query)
    except MessagesError as exc:
        raise error(exc) from None


@router.get("/approvals/{call_id}", response_model=MessagesApprovalPreview)
def approval(call_id: str, user: User):
    try:
        return get_messages_service().approval(user.actor, call_id)
    except MessagesError as exc:
        raise error(exc) from None


@router.get("/permissions", response_model=MessagesPermissionStatus)
def permission_status(_user: User):
    return get_messages_service().permission_status()


@router.post("/permissions/contacts", response_model=MessagesContactsPermissionStatus)
def request_contacts_permission(user: User):
    try:
        return get_messages_service().request_contacts_access(user.actor)
    except MessagesError as exc:
        raise error(exc) from None
