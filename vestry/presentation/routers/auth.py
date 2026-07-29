"""User auth endpoints for the product surface."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)

from vestry.application.services.avatar_storage import (
    AvatarStorageError,
    AvatarTooLargeError,
    UnsupportedAvatarImageError,
)
from vestry.application.services.product_auth import (
    LegacyProductLoginDisabled,
    ProductAuthFacade,
    ProductAuthUnavailable,
    ProductAuthUser,
)
from vestry.automation.service import AutomationService
from vestry.config import settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.storage.avatars import build_avatar_storage
from vestry.presentation.dependencies import get_memory_service
from vestry.presentation.dependencies.auth import (
    USER_SESSION_COOKIE_NAME,
    USER_SESSION_TTL_SECONDS,
    USER_WRITE_HEADER_NAME,
    USER_WRITE_HEADER_VALUE,
    CurrentUser,
    check_login_rate_limit,
    get_current_user,
    get_supabase_current_user,
    issue_user_session_cookie,
)
from vestry.presentation.dependencies.providers import get_automation_service
from vestry.presentation.routers.admin_auth import _client_ip, _is_secure_request
from vestry.presentation.schemas.auth import (
    UserLoginRequest,
    UserMeResponse,
    UserProfileUpdateRequest,
    UserRuntimeCapabilities,
)

router = APIRouter(prefix="/auth", tags=["Auth"])

AVATAR_UPLOAD_MAX_BYTES = 2 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024


def _supabase_product_auth_enabled() -> bool:
    return bool(settings.supabase_url)


def _product_auth_facade(memory: MemoryService | None) -> ProductAuthFacade:
    return ProductAuthFacade(
        memory=memory,
        avatar_storage=build_avatar_storage(),
        supabase_product_auth_enabled=_supabase_product_auth_enabled(),
    )


def _runtime_capabilities() -> UserRuntimeCapabilities:
    curated_enabled = bool(settings.use_curated_memory)
    return UserRuntimeCapabilities(
        curated_memory=curated_enabled,
        dream_profile=curated_enabled,
    )


@router.post("/login")
async def user_login(
    body: UserLoginRequest,
    request: Request,
    response: Response,
    memory: MemoryService | None = Depends(get_memory_service),
) -> UserMeResponse:
    facade = _product_auth_facade(memory)
    if not _supabase_product_auth_enabled():
        client_ip = _client_ip(request)
        check_login_rate_limit(f"{client_ip}:{body.username.strip().lower()}")
    try:
        user = await facade.authenticate_legacy(
            username=body.username,
            password=body.password,
        )
    except LegacyProductLoginDisabled as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ProductAuthUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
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
        timezone=user.timezone,
        expires_in_seconds=USER_SESSION_TTL_SECONDS,
        capabilities=_runtime_capabilities(),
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


def _set_user_session_cookie(
    request: Request,
    response: Response,
    user: CurrentUser,
) -> None:
    try:
        cookie_value = issue_user_session_cookie(user_id=user.id)
    except RuntimeError:
        raise HTTPException(
            status_code=503,
            detail="User session unavailable: session secret missing.",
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


@router.post("/session")
async def sync_user_session(
    request: Request,
    response: Response,
    user: CurrentUser = Depends(get_supabase_current_user),
) -> UserMeResponse:
    """Exchange the renderer's Supabase identity for one local desktop session."""
    _set_user_session_cookie(request, response, user)
    return _auth_user_response(user)


@router.get("/me")
async def user_me(
    user: CurrentUser = Depends(get_current_user),
) -> UserMeResponse:
    """Read the current identity without mutating the local session cookie."""
    return _auth_user_response(user)


@router.post("/me/avatar")
async def upload_user_avatar(
    user_write_header: str | None = Header(default=None, alias=USER_WRITE_HEADER_NAME),
    user: CurrentUser = Depends(get_current_user),
    memory: MemoryService | None = Depends(get_memory_service),
    file: UploadFile = File(...),
) -> UserMeResponse:
    if user_write_header != USER_WRITE_HEADER_VALUE:
        raise HTTPException(status_code=403, detail="Missing user write header")
    try:
        raw = await _read_upload_bytes_limited(file, max_bytes=AVATAR_UPLOAD_MAX_BYTES)
        updated = await _product_auth_facade(memory).update_avatar(
            user_id=user.id,
            raw=raw,
        )
    except AvatarTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except UnsupportedAvatarImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AvatarStorageError as exc:
        raise HTTPException(status_code=502, detail="Avatar upload failed") from exc
    except ProductAuthUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _auth_user_response(updated)


@router.patch("/me")
async def update_user_me(
    body: UserProfileUpdateRequest,
    user_write_header: str | None = Header(default=None, alias=USER_WRITE_HEADER_NAME),
    user: CurrentUser = Depends(get_current_user),
    memory: MemoryService | None = Depends(get_memory_service),
    automation_service: AutomationService | None = Depends(get_automation_service),
) -> UserMeResponse:
    if user_write_header != USER_WRITE_HEADER_VALUE:
        raise HTTPException(status_code=403, detail="Missing user write header")
    try:
        updated = await _product_auth_facade(memory).update_profile(
            user_id=user.id,
            username=body.username,
            display_name=body.display_name,
            avatar_url=body.avatar_url,
            timezone=body.timezone,
        )
        if (
            automation_service is not None
            and updated.timezone != user.timezone
        ):
            await automation_service.rebase_user_timezone(
                user_id=user.actor,
                timezone_name=updated.timezone,
            )
    except ProductAuthUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _auth_user_response(updated)


async def _read_upload_bytes_limited(
    file: UploadFile,
    *,
    max_bytes: int,
) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AvatarTooLargeError("Avatar file too large (max 2MB)")
        chunks.append(chunk)
    return b"".join(chunks)


def _auth_user_response(user: ProductAuthUser | CurrentUser) -> UserMeResponse:
    return UserMeResponse(
        authenticated=True,
        id=str(user.id),
        username=user.username,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        is_admin=user.is_admin,
        timezone=user.timezone,
        expires_in_seconds=USER_SESSION_TTL_SECONDS,
        capabilities=_runtime_capabilities(),
    )
