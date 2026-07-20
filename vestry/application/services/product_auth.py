"""Product auth/profile use cases."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from vestry.application.services.avatar_storage import AvatarStorageService
from vestry.application.services.profiles import ProfileService, UserProfile
from vestry.application.services.users import AppUser, UserService
from vestry.ledger.business_date import DEFAULT_LEDGER_TIMEZONE


class LegacyProductLoginDisabled(RuntimeError):
    """Raised when legacy login is called while Supabase Auth owns login."""


class ProductAuthUnavailable(RuntimeError):
    """Raised when required auth/profile backing services are unavailable."""


@dataclass(frozen=True, slots=True)
class ProductAuthUser:
    id: UUID
    username: str
    display_name: str | None
    avatar_url: str | None
    is_admin: bool
    timezone: str = DEFAULT_LEDGER_TIMEZONE


class ProductAuthFacade:
    def __init__(
        self,
        *,
        memory,
        avatar_storage: AvatarStorageService,
        supabase_product_auth_enabled: bool,
        profile_service_factory=None,
        user_service_factory=None,
    ) -> None:
        self._memory = memory
        self._avatar_storage = avatar_storage
        self._supabase_product_auth_enabled = supabase_product_auth_enabled
        self._profile_service_factory = profile_service_factory or ProfileService
        self._user_service_factory = user_service_factory or UserService

    async def authenticate_legacy(
        self,
        *,
        username: str,
        password: str,
    ) -> ProductAuthUser | None:
        if self._supabase_product_auth_enabled:
            raise LegacyProductLoginDisabled(
                "Product login is handled by Supabase Auth"
            )
        user_service = self._legacy_user_service()
        user = await user_service.authenticate(username=username, password=password)
        return _app_user_to_auth_user(user) if user is not None else None

    async def update_avatar(
        self,
        *,
        user_id: UUID,
        raw: bytes,
    ) -> ProductAuthUser:
        public_url = await self._avatar_storage.upload_user_avatar(
            user_id=user_id,
            raw=raw,
        )
        if self._supabase_product_auth_enabled:
            profile = await self._profile_service_factory().update_avatar_only(
                auth_user_id=user_id,
                avatar_url=public_url,
            )
            return _profile_to_auth_user(profile)
        updated = await self._legacy_user_service().update_avatar_only(
            user_id=user_id,
            avatar_url=public_url,
        )
        return _app_user_to_auth_user(updated)

    async def update_profile(
        self,
        *,
        user_id: UUID,
        username: str | None,
        display_name: str | None,
        avatar_url: str | None,
        timezone: str | None = None,
    ) -> ProductAuthUser:
        if self._supabase_product_auth_enabled:
            profile = await self._profile_service_factory().update_profile(
                auth_user_id=user_id,
                username=username,
                display_name=display_name,
                avatar_url=avatar_url,
                timezone=timezone,
            )
            return _profile_to_auth_user(profile)
        updated = await self._legacy_user_service().update_profile(
            user_id=user_id,
            username=username,
            display_name=display_name,
            avatar_url=avatar_url,
            timezone=timezone,
        )
        return _app_user_to_auth_user(updated)

    def _legacy_user_service(self):
        if self._memory is None:
            raise ProductAuthUnavailable("memory service unavailable")
        return self._user_service_factory(self._memory)


def _profile_to_auth_user(profile: UserProfile) -> ProductAuthUser:
    return ProductAuthUser(
        id=profile.auth_user_id,
        username=profile.username,
        display_name=profile.display_name,
        avatar_url=profile.avatar_url,
        is_admin=profile.is_admin,
        timezone=profile.timezone or DEFAULT_LEDGER_TIMEZONE,
    )


def _app_user_to_auth_user(user: AppUser) -> ProductAuthUser:
    return ProductAuthUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        is_admin=user.is_admin,
        timezone=user.timezone,
    )
