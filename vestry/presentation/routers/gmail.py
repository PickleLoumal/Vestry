"""Authenticated native Gmail connection controls. Tokens never leave this owner."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from vestry.plugins.gmail.contracts import CATALOG
from vestry.plugins.gmail.credentials import GmailError
from vestry.plugins.gmail.policy import GmailPreferences
from vestry.plugins.gmail.runtime import get_gmail_auth
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/plugins/gmail", tags=["Gmail Connection"])
User = Annotated[CurrentUser, Depends(get_current_user)]


class GmailConnectionStatus(BaseModel):
    available: bool
    status: Literal["connected", "disconnected", "reauth_required"]
    email: str | None


class GmailLoginResponse(BaseModel):
    id: str
    authorization_url: str


class GmailLoginStatus(BaseModel):
    id: str
    status: Literal["pending", "completed", "failed", "cancelled"]
    error: str | None


class GmailDisconnectResponse(BaseModel):
    remote_revocation_confirmed: bool


class GmailToolSummary(BaseModel):
    name: str
    description: str
    read_only: bool


class GmailSettingsResponse(BaseModel):
    preferences: GmailPreferences
    tools: list[GmailToolSummary]


@router.get("/settings", response_model=GmailSettingsResponse)
async def settings(user: User):
    return GmailSettingsResponse(
        preferences=get_gmail_auth().preferences(user.actor),
        tools=[
            GmailToolSummary(
                name=tool.name, description=tool.description, read_only=not tool.write
            )
            for tool in CATALOG
        ],
    )


@router.put("/settings", response_model=GmailPreferences)
async def update_settings(payload: GmailPreferences, user: User):
    try:
        await get_gmail_auth().set_preferences(user.actor, payload)
        return payload
    except GmailError as exc:
        raise error(exc) from None
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Unknown Gmail tool preference"
        ) from None


def error(exc: GmailError) -> HTTPException:
    return HTTPException(
        status_code=404 if exc.code == "login_not_found" else 409,
        detail={"code": exc.code},
    )


@router.get("", response_model=GmailConnectionStatus)
async def status(user: User):
    return get_gmail_auth().status(user.actor)


@router.post("/login", response_model=GmailLoginResponse)
async def login(user: User):
    try:
        return await get_gmail_auth().start(user.actor)
    except GmailError as exc:
        raise error(exc) from None


@router.get("/login/{attempt_id}", response_model=GmailLoginStatus)
async def login_status(attempt_id: str, user: User):
    try:
        return get_gmail_auth().login_status(user.actor, attempt_id)
    except GmailError as exc:
        raise error(exc) from None


@router.delete("/login/{attempt_id}", status_code=204)
async def cancel_login(attempt_id: str, user: User):
    try:
        await get_gmail_auth().cancel(user.actor, attempt_id)
        return Response(status_code=204)
    except GmailError as exc:
        raise error(exc) from None


@router.delete("", response_model=GmailDisconnectResponse)
async def disconnect(user: User):
    return GmailDisconnectResponse(
        remote_revocation_confirmed=await get_gmail_auth().disconnect(user.actor)
    )
