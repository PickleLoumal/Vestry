"""Authenticated native Gmail connection controls. Tokens never leave this owner."""

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from vestry.analysis_runtime import AnalysisWorkspaceService
from vestry.infrastructure.credentials import CredentialError
from vestry.plugins.gmail.contracts import CATALOG, Message, ReadAttachment
from vestry.plugins.gmail.errors import GmailError
from vestry.plugins.gmail.policy import GmailPreferences
from vestry.plugins.gmail.runtime import get_gmail_auth
from vestry.plugins.gmail.service import GmailService
from vestry.presentation.dependencies import get_analysis_workspace_service
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.schemas.ws import ChatAttachmentReferenceModel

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


class GmailMessagePreview(Message):
    """The same normalized message returned by the native Gmail read tool."""


@router.post(
    "/sessions/{session_id}/attachments", response_model=ChatAttachmentReferenceModel
)
async def preview_attachment(
    session_id: str,
    payload: ReadAttachment,
    user: User,
    workspace: Annotated[
        AnalysisWorkspaceService, Depends(get_analysis_workspace_service)
    ],
):
    """Open an attachment through the same session file owner used by Gmail tools."""
    auth = get_gmail_auth()
    try:
        preferences = auth.preferences(user.actor)
        preference = preferences.tools.get("read_attachment")
        if not preferences.enabled or (preference and not preference.enabled):
            raise HTTPException(status_code=403, detail={"code": "gmail_read_disabled"})
        result = await GmailService(auth, user.actor, session_id, workspace).execute(
            "read_attachment", payload.model_dump(exclude_none=True)
        )
    except (GmailError, CredentialError) as exc:
        raise error(exc) from None
    attachment = result["attachment"]
    source_id = attachment["source_id"]
    return ChatAttachmentReferenceModel(
        id=source_id,
        name=attachment["filename"],
        mediaType=attachment["mime_type"],
        sourceId=source_id,
        relativePath=attachment["path"].removeprefix("/data/"),
        sha256=attachment["sha256"],
        byteLength=attachment["size"],
        contentHref=(
            f"/agents/sessions/{quote(session_id, safe='')}/attachments/"
            f"{quote(source_id, safe='')}/content"
        ),
    )


@router.get("/messages/{message_id}", response_model=GmailMessagePreview)
async def preview_message(message_id: str, user: User):
    """Read one email explicitly opened by the user, without a model turn."""
    auth = get_gmail_auth()
    try:
        preferences = auth.preferences(user.actor)
        preference = preferences.tools.get("read_email")
        if not preferences.enabled or (preference and not preference.enabled):
            raise HTTPException(status_code=403, detail={"code": "gmail_read_disabled"})
        # Reading a message needs no analysis workspace or session artifact writes.
        result = await GmailService(auth, user.actor, "", None).execute(
            "read_email", {"message_id": message_id, "format": "full"}
        )
        return result["messages"][0]
    except (GmailError, CredentialError) as exc:
        raise error(exc) from None


@router.get("/settings", response_model=GmailSettingsResponse)
async def settings(user: User):
    try:
        preferences = get_gmail_auth().preferences(user.actor)
    except CredentialError as exc:
        raise error(exc) from None
    return GmailSettingsResponse(
        preferences=preferences,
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
    except (GmailError, CredentialError) as exc:
        raise error(exc) from None
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Unknown Gmail tool preference"
        ) from None


def error(exc: GmailError | CredentialError) -> HTTPException:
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
    try:
        return GmailDisconnectResponse(
            remote_revocation_confirmed=await get_gmail_auth().disconnect(user.actor)
        )
    except CredentialError as exc:
        raise error(exc) from None
