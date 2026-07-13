"""Deep application service for the onboarding state machine."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from vestry.onboarding.apply import (
    OnboardingStageApplier,
    UnavailableOnboardingStageApplier,
)
from vestry.onboarding.defaults import (
    budget_draft_from_confirmed_categories,
    default_draft_for_next_step,
)
from vestry.onboarding.drafts import validate_stage_draft
from vestry.onboarding.errors import (
    DraftVersionConflictError,
    InvalidStageDraftError,
    OnboardingCompletedError,
    OnboardingError,
    OnboardingNotStartedError,
    StageApplicationError,
    StageOutOfOrderError,
)
from vestry.onboarding.models import (
    OnboardingStageStatus,
    OnboardingState,
    OnboardingStatus,
    OnboardingStep,
)
from vestry.onboarding.repository import OnboardingRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OnboardingConfirmation:
    state: OnboardingState
    confirmed_step: OnboardingStep
    created_entity_ids: list[str]
    idempotent_retry: bool


class OnboardingService:
    def __init__(
        self,
        *,
        repository: OnboardingRepository,
        session_id_factory: Callable[[], str] | None = None,
        stage_applier: OnboardingStageApplier | None = None,
    ) -> None:
        self._repository = repository
        self._session_id_factory = session_id_factory or (lambda: str(uuid.uuid4()))
        self._stage_applier = stage_applier or UnavailableOnboardingStageApplier()

    async def get_state(self, owner_user_id: str) -> OnboardingState:
        existing = await self._repository.get(owner_user_id)
        return existing or OnboardingState.not_started(owner_user_id)

    async def start(self, owner_user_id: str) -> OnboardingState:
        return await self._repository.start(
            owner_user_id=owner_user_id,
            session_id=self._session_id_factory(),
        )

    async def save_welcome(self, owner_user_id: str, locale: str) -> OnboardingState:
        state = await self.get_state(owner_user_id)
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before saving welcome")
        if state.status == OnboardingStatus.COMPLETED:
            raise OnboardingCompletedError("Completed onboarding cannot be changed")
        return await self._repository.save_welcome(
            owner_user_id=owner_user_id,
            locale=locale,
        )

    async def replace_stage_draft(
        self,
        owner_user_id: str,
        step: OnboardingStep | str,
        draft: Mapping[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        normalized_step = OnboardingStep(step)
        state = await self.get_state(owner_user_id)
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before saving a draft")
        if state.status == OnboardingStatus.COMPLETED:
            raise OnboardingCompletedError("Completed onboarding cannot be changed")
        if state.current_step != normalized_step:
            raise StageOutOfOrderError(
                "Only the current onboarding stage can be changed",
                current_step=(state.current_step.value if state.current_step else None),
            )
        try:
            return await self._repository.replace_stage_draft(
                owner_user_id=owner_user_id,
                step=normalized_step,
                draft=dict(draft),
                expected_version=expected_version,
            )
        except DraftVersionConflictError as exc:
            latest = await self.get_state(owner_user_id)
            raise DraftVersionConflictError(
                exc.message,
                **exc.context,
                state=latest.to_dict(),
            ) from exc

    async def confirm(
        self,
        owner_user_id: str,
        step: OnboardingStep | str,
        expected_version: int,
    ) -> OnboardingConfirmation:
        normalized_step = OnboardingStep(step)
        state = await self.get_state(owner_user_id)
        stage = state.stage(normalized_step)
        if stage.status == OnboardingStageStatus.CONFIRMED:
            if stage.version != expected_version:
                raise self._version_conflict(
                    state=state,
                    expected_version=expected_version,
                    current_version=stage.version,
                )
            return OnboardingConfirmation(
                state=state,
                confirmed_step=normalized_step,
                created_entity_ids=list(stage.confirmed_entity_ids),
                idempotent_retry=True,
            )
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError(
                "Start onboarding before confirming a stage"
            )
        if state.status == OnboardingStatus.COMPLETED:
            raise OnboardingCompletedError("Completed onboarding cannot be changed")
        if state.current_step != normalized_step:
            raise StageOutOfOrderError(
                "Only the current onboarding stage can be confirmed",
                current_step=(state.current_step.value if state.current_step else None),
            )
        if stage.version != expected_version:
            raise self._version_conflict(
                state=state,
                expected_version=expected_version,
                current_version=stage.version,
            )

        validated_draft = validate_stage_draft(normalized_step, stage.draft)
        if normalized_step == OnboardingStep.BUDGET:
            confirmed_categories = state.stage(OnboardingStep.CATEGORIES).draft.get(
                "categories", []
            )
            allowed_category_ids = {
                str(row["entity_id"])
                for row in confirmed_categories
                if row.get("entity_id")
                and row.get("category_type") == "expense"
                and row.get("parent_draft_id") is None
            }
            requested_category_ids = {
                str(row["category_id"])
                for row in validated_draft.get("allocations", [])
            }
            invalid_category_ids = requested_category_ids - allowed_category_ids
            if invalid_category_ids:
                raise InvalidStageDraftError(
                    "Budget allocations may only use confirmed root expense categories",
                    invalid_category_ids=sorted(invalid_category_ids),
                )
            reporting_currency = str(
                state.stage(OnboardingStep.ACCOUNTS).draft.get("reporting_currency", "")
            ).upper()
            if validated_draft.get("currency", "").upper() != reporting_currency:
                raise InvalidStageDraftError(
                    "Budget currency must match the confirmed reporting currency",
                    reporting_currency=reporting_currency,
                )
        idempotency_key = (
            f"onboarding:{owner_user_id}:{normalized_step.value}:{stage.version}"
        )
        claim_token = uuid.uuid4().hex
        try:
            await self._repository.claim_stage_application(
                owner_user_id=owner_user_id,
                step=normalized_step,
                expected_version=expected_version,
                claim_token=claim_token,
            )
        except DraftVersionConflictError as exc:
            latest = await self.get_state(owner_user_id)
            raise DraftVersionConflictError(
                exc.message,
                **exc.context,
                state=latest.to_dict(),
            ) from exc

        try:
            created_entity_ids = await self._stage_applier.apply(
                owner_user_id=owner_user_id,
                step=normalized_step,
                draft=validated_draft,
                idempotency_key=idempotency_key,
            )
            confirmed_draft: dict[str, Any] | None = None
            next_stage_draft: dict[str, Any] | None = None
            if normalized_step == OnboardingStep.CATEGORIES:
                rows = list(stage.draft.get("categories") or [])
                if len(rows) != len(created_entity_ids):
                    raise RuntimeError(
                        "category applier must return one entity id per draft row"
                    )
                confirmed_draft = {
                    **stage.draft,
                    "categories": [
                        {**row, "entity_id": entity_id}
                        for row, entity_id in zip(rows, created_entity_ids, strict=True)
                    ],
                }
                next_stage_draft = budget_draft_from_confirmed_categories(
                    state,
                    confirmed_draft,
                )
            else:
                next_index = list(OnboardingStep).index(normalized_step) + 1
                if next_index < len(list(OnboardingStep)):
                    next_stage_draft = default_draft_for_next_step(
                        list(OnboardingStep)[next_index]
                    )
            confirmed_state = await self._repository.confirm_stage(
                owner_user_id=owner_user_id,
                step=normalized_step,
                expected_version=expected_version,
                claim_token=claim_token,
                created_entity_ids=created_entity_ids,
                confirmed_draft=confirmed_draft,
                next_stage_draft=next_stage_draft,
            )
        except asyncio.CancelledError:
            await self._release_claim_safely(owner_user_id, claim_token)
            raise
        except OnboardingError:
            await self._release_claim_safely(owner_user_id, claim_token)
            raise
        except Exception as exc:
            logger.exception(
                "onboarding_stage_application_failed",
                extra={
                    "owner_user_id": owner_user_id,
                    "step": normalized_step.value,
                },
            )
            await self._release_claim_safely(owner_user_id, claim_token)
            raise StageApplicationError(
                "Unable to apply onboarding stage",
                reason="formal_write_failed",
            ) from exc
        return OnboardingConfirmation(
            state=confirmed_state,
            confirmed_step=normalized_step,
            created_entity_ids=created_entity_ids,
            idempotent_retry=False,
        )

    async def _release_claim_safely(
        self,
        owner_user_id: str,
        claim_token: str,
    ) -> None:
        try:
            await self._repository.release_stage_application(
                owner_user_id=owner_user_id,
                claim_token=claim_token,
            )
        except Exception:
            logger.exception(
                "onboarding_stage_claim_release_failed",
                extra={"owner_user_id": owner_user_id},
            )

    @staticmethod
    def _version_conflict(
        *,
        state: OnboardingState,
        expected_version: int,
        current_version: int,
    ) -> DraftVersionConflictError:
        return DraftVersionConflictError(
            "Draft version does not match the current stage",
            expected_version=expected_version,
            current_version=current_version,
            state=state.to_dict(),
        )


def build_onboarding_service() -> OnboardingService:
    from vestry.onboarding.ledger_apply import LedgerOnboardingStageApplier
    from vestry.onboarding.postgres import PostgresOnboardingRepository
    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
    )

    return OnboardingService(
        repository=PostgresOnboardingRepository(),
        stage_applier=LedgerOnboardingStageApplier(
            curated_memory=get_curated_memory_service(),
        ),
    )
