"""Application service for the production form-driven onboarding flow."""

from __future__ import annotations

from functools import partial
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.presentation.dependencies.providers import get_market_data_engine

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from vestry.onboarding.drafts import OnboardingDraft, validate_onboarding_draft
from vestry.onboarding.errors import (
    DraftVersionConflictError,
    InvalidStageDraftError,
    OnboardingCompletedError,
    OnboardingError,
    OnboardingNotStartedError,
    StageApplicationError,
    StageOutOfOrderError,
)
from vestry.onboarding.ledger_apply import (
    LedgerOnboardingApplier,
    build_initial_health_snapshot,
)
from vestry.onboarding.models import OnboardingState, OnboardingStatus, OnboardingStep
from vestry.onboarding.postgres import PostgresOnboardingRepository
from vestry.onboarding.repository import OnboardingRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CsvOnboardingImport:
    session_id: str
    accounts_confirmed: bool
    categories_confirmed: bool
    account_ids: list[str]
    category_ids: list[str]


@dataclass(frozen=True, slots=True)
class OnboardingCompletion:
    state: OnboardingState
    entity_ids_by_type: dict[str, list[str]]
    health_snapshot: dict[str, Any]
    idempotent_retry: bool


class OnboardingApplier(Protocol):
    async def apply(
        self,
        *,
        owner_user_id: str,
        draft: OnboardingDraft,
        idempotency_key: str,
        csv_entity_ids_by_type: dict[str, list[str]] | None = None,
    ) -> dict[str, list[str]]: ...


class OnboardingService:
    def __init__(
        self,
        *,
        repository: OnboardingRepository,
        applier: OnboardingApplier | None = None,
    ) -> None:
        self._repository = repository
        self._applier = applier or LedgerOnboardingApplier()

    async def get_state(self, owner_user_id: str) -> OnboardingState:
        return await self._repository.get(owner_user_id) or OnboardingState.not_started(
            owner_user_id
        )

    async def start(self, owner_user_id: str) -> OnboardingState:
        return await self._repository.start(owner_user_id=owner_user_id)

    async def replace_draft(
        self,
        owner_user_id: str,
        *,
        current_step: OnboardingStep | str,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        state = await self.get_state(owner_user_id)
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before saving progress")
        if state.status == OnboardingStatus.COMPLETED:
            raise OnboardingCompletedError("Completed onboarding cannot be changed")
        try:
            step = OnboardingStep(current_step)
        except ValueError as exc:
            raise StageOutOfOrderError("Unknown onboarding step") from exc
        try:
            return await self._repository.replace_draft(
                owner_user_id=owner_user_id,
                current_step=step,
                draft=draft,
                expected_version=expected_version,
            )
        except DraftVersionConflictError as exc:
            latest = await self.get_state(owner_user_id)
            raise DraftVersionConflictError(
                exc.message, **{**exc.context, "state": latest.to_dict()}
            ) from exc

    async def complete(
        self,
        owner_user_id: str,
        *,
        expected_version: int,
        csv_import: CsvOnboardingImport | None = None,
    ) -> OnboardingCompletion:
        state = await self.get_state(owner_user_id)
        if state.status == OnboardingStatus.COMPLETED:
            return OnboardingCompletion(
                state=state,
                entity_ids_by_type=state.completion_entity_ids_by_type,
                health_snapshot=state.initial_health_snapshot or {},
                idempotent_retry=True,
            )
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before completing it")
        if state.current_step != OnboardingStep.REVIEW:
            raise StageOutOfOrderError(
                "Review onboarding details before completing setup",
                current_step=state.current_step.value if state.current_step else None,
            )
        if state.version != expected_version:
            raise DraftVersionConflictError(
                "Onboarding changed before completion",
                expected_version=expected_version,
                current_version=state.version,
                state=state.to_dict(),
            )

        draft = validate_onboarding_draft(state.draft)
        csv_ids: dict[str, list[str]] | None = None
        if draft.source == "csv":
            if (
                csv_import is None
                or csv_import.session_id != draft.csv_import_session_id
            ):
                raise InvalidStageDraftError(
                    "The selected CSV import could not be verified"
                )
            if not csv_import.accounts_confirmed or not csv_import.categories_confirmed:
                raise InvalidStageDraftError(
                    "Confirm imported accounts and categories before finishing"
                )
            csv_ids = {
                "accounts": csv_import.account_ids,
                "categories": csv_import.category_ids,
            }

        claim_token = uuid.uuid4().hex
        try:
            await self._repository.claim_completion(
                owner_user_id=owner_user_id,
                expected_version=expected_version,
                claim_token=claim_token,
            )
            entity_ids = await self._applier.apply(
                owner_user_id=owner_user_id,
                draft=draft,
                idempotency_key=f"onboarding:{owner_user_id}:{expected_version}",
                csv_entity_ids_by_type=csv_ids,
            )
            health = build_initial_health_snapshot(draft)
            completed = await self._repository.finish_completion(
                owner_user_id=owner_user_id,
                claim_token=claim_token,
                entity_ids_by_type=entity_ids,
                health_snapshot=health,
            )
        except asyncio.CancelledError:
            await self._release_claim(owner_user_id, claim_token)
            raise
        except OnboardingError:
            await self._release_claim(owner_user_id, claim_token)
            raise
        except Exception as exc:
            logger.exception(
                "onboarding_completion_failed", extra={"owner_user_id": owner_user_id}
            )
            await self._release_claim(owner_user_id, claim_token)
            raise StageApplicationError(
                "Unable to create the onboarding workspace",
                reason="formal_write_failed",
            ) from exc
        return OnboardingCompletion(
            state=completed,
            entity_ids_by_type=entity_ids,
            health_snapshot=health,
            idempotent_retry=False,
        )

    async def _release_claim(self, owner_user_id: str, claim_token: str) -> None:
        try:
            await asyncio.shield(
                self._repository.release_completion(
                    owner_user_id=owner_user_id, claim_token=claim_token
                )
            )
        except Exception:
            logger.exception(
                "onboarding_completion_claim_release_failed",
                extra={"owner_user_id": owner_user_id},
            )


def build_onboarding_service() -> OnboardingService:
    return OnboardingService(
        repository=PostgresOnboardingRepository(),
        applier=LedgerOnboardingApplier(account_repository_factory=partial(
            LedgerAccountRepository, market_data_provider=get_market_data_engine()
        )),
    )
