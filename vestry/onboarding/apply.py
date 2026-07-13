"""Boundary for applying a validated onboarding stage to product stores."""

from __future__ import annotations

from typing import Any, Protocol

from vestry.onboarding.models import OnboardingStep


class OnboardingStageApplier(Protocol):
    async def apply(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        draft: dict[str, Any],
        idempotency_key: str,
    ) -> list[str]: ...


class UnavailableOnboardingStageApplier:
    async def apply(self, **_kwargs: Any) -> list[str]:
        raise RuntimeError("onboarding stage applier is unavailable")


class OnboardingCompletionApplier(Protocol):
    async def apply_all(
        self,
        *,
        owner_user_id: str,
        drafts: dict[str, dict[str, Any]],
        idempotency_key: str,
    ) -> dict[str, list[str]]: ...


class UnavailableOnboardingCompletionApplier:
    async def apply_all(self, **_kwargs: Any) -> dict[str, list[str]]:
        raise RuntimeError("onboarding completion applier is unavailable")
