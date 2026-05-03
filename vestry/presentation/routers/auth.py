"""User auth endpoints for the product surface."""

from __future__ import annotations

import time
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, Response, UploadFile

from vestry.application.services.users import UserService
from vestry.config import settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.presentation.dependencies import get_memory_service
from vestry.presentation.dependencies.auth import (
    CurrentUser,
    USER_SESSION_COOKIE_NAME,
    USER_SESSION_TTL_SECONDS,
    USER_WRITE_HEADER_NAME,
    USER_WRITE_HEADER_VALUE,
    get_current_user,
    issue_user_session_cookie,
    check_login_rate_limit,
)
from vestry.presentation.routers.admin_auth import _client_ip, _is_secure_request
from vestry.presentation.schemas.auth import UserLoginRequest, UserMeResponse, UserProfileUpdateRequest

router = APIRouter(prefix="/auth", tags=["Auth"])

_AVATAR_MAX_BYTES = 2 * 1024 * 1024


def _detect_image_format(data: bytes) -> str | None:
    """Return on-disk extension key: jpg | png | webp."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return None


def _persist_user_avatar_file(*, user_id: UUID, raw: bytes) -> str:
    fmt = _detect_image_format(raw)
    if fmt is None:
        raise ValueError("unsupported or corrupt image (use JPEG, PNG, or WebP)")
    root = Path(settings.user_avatar_upload_root).resolve()
    avatars_dir = root / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)
    for existing in avatars_dir.glob(f"{user_id}.*"):
        if existing.is_file():
            existing.unlink()
    filename = f"{user_id}.{fmt}"
    dest = avatars_dir / filename
    dest.write_bytes(raw)
    return f"/uploads/avatars/{filename}?v={int(time.time())}"


@router.post("/login")
async def user_login(
    body: UserLoginRequest,
    request: Request,
    response: Response,
    memory: MemoryService | None = Depends(get_memory_service),
) -> UserMeResponse:
    if memory is None:
        raise HTTPException(status_code=503, detail="memory service unavailable")
    client_ip = _client_ip(request)
    check_login_rate_limit(f"{client_ip}:{body.username.strip().lower()}")
    user = await UserService(memory).authenticate(
        username=body.username,
        password=body.password,
    )
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    try:
        cookie_value = issue_user_session_cookie(user_id=user.id)
    except RuntimeError:
        raise HTTPException(
            status_code=503,
            detail="User login unavailable: session secret missing.",
        ) from None
    response.set_cookie(
        key=USER_SESSION_COOKIE_NAME,
        value=cookie_value,
        max_age=USER_SESSION_TTL_SECONDS,
        httponly=True,
        samesite="strict",
        secure=_is_secure_request(request),
        path="/",
    )
    return UserMeResponse(
        authenticated=True,
        id=str(user.id),
        username=user.username,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        is_admin=user.is_admin,
        expires_in_seconds=USER_SESSION_TTL_SECONDS,
    )


@router.post("/logout", status_code=204)
async def user_logout(request: Request, response: Response) -> Response:
    response.delete_cookie(
        key=USER_SESSION_COOKIE_NAME,
        path="/",
        samesite="strict",
        secure=_is_secure_request(request),
        httponly=True,
    )
    response.status_code = 204
    return response


@router.get("/me")
async def user_me(user: CurrentUser = Depends(get_current_user)) -> UserMeResponse:
    return UserMeResponse(
        authenticated=True,
        id=str(user.id),
        username=user.username,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        is_admin=user.is_admin,
        expires_in_seconds=USER_SESSION_TTL_SECONDS,
    )


@router.post("/me/avatar")
async def upload_user_avatar(
    user_write_header: str | None = Header(default=None, alias=USER_WRITE_HEADER_NAME),
    user: CurrentUser = Depends(get_current_user),
    memory: MemoryService | None = Depends(get_memory_service),
    file: UploadFile = File(...),
) -> UserMeResponse:
    if user_write_header != USER_WRITE_HEADER_VALUE:
        raise HTTPException(status_code=403, detail="Missing user write header")
    if memory is None:
        raise HTTPException(status_code=503, detail="memory service unavailable")
    raw = await file.read()
    if len(raw) > _AVATAR_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Avatar file too large (max 2MB)")
    try:
        public_url = _persist_user_avatar_file(user_id=user.id, raw=raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        updated = await UserService(memory).update_avatar_only(
            user_id=user.id,
            avatar_url=public_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return UserMeResponse(
        authenticated=True,
        id=str(updated.id),
        username=updated.username,
        display_name=updated.display_name,
        avatar_url=updated.avatar_url,
        is_admin=updated.is_admin,
        expires_in_seconds=USER_SESSION_TTL_SECONDS,
    )


@router.patch("/me")
async def update_user_me(
    body: UserProfileUpdateRequest,
    user_write_header: str | None = Header(default=None, alias=USER_WRITE_HEADER_NAME),
    user: CurrentUser = Depends(get_current_user),
    memory: MemoryService | None = Depends(get_memory_service),
) -> UserMeResponse:
    if user_write_header != USER_WRITE_HEADER_VALUE:
        raise HTTPException(status_code=403, detail="Missing user write header")
    if memory is None:
        raise HTTPException(status_code=503, detail="memory service unavailable")
    try:
        updated = await UserService(memory).update_profile(
            user_id=user.id,
            username=body.username,
            display_name=body.display_name,
            avatar_url=body.avatar_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return UserMeResponse(
        authenticated=True,
        id=str(updated.id),
        username=updated.username,
        display_name=updated.display_name,
        avatar_url=updated.avatar_url,
        is_admin=updated.is_admin,
        expires_in_seconds=USER_SESSION_TTL_SECONDS,
    )
