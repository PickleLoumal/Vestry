"""Deep application service for the onboarding state machine."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from vestry.onboarding.apply import (
    OnboardingCompletionApplier,
    OnboardingStageApplier,
    UnavailableOnboardingCompletionApplier,
    UnavailableOnboardingStageApplier,
)
from vestry.onboarding.category_recommendations import recommended_categories_draft
from vestry.onboarding.defaults import (
    budget_draft_from_confirmed_categories,
    budget_draft_from_reviewed_stages,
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
from vestry.onboarding.health import build_initial_health_snapshot
from vestry.onboarding.models import (
    ONBOARDING_STEP_ORDER,
    OnboardingStageStatus,
    OnboardingState,
    OnboardingStatus,
    OnboardingStep,
)
from vestry.onboarding.repository import OnboardingRepository
from vestry.ledger.business_date import ledger_business_date

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OnboardingConfirmation:
    state: OnboardingState
    confirmed_step: OnboardingStep
    created_entity_ids: list[str]
    idempotent_retry: bool


@dataclass(frozen=True, slots=True)
class OnboardingStageReview:
    state: OnboardingState
    reviewed_step: OnboardingStep
    idempotent_retry: bool


@dataclass(frozen=True, slots=True)
class OnboardingCompletion:
    state: OnboardingState
    entity_ids_by_type: dict[str, list[str]]
    health_snapshot: dict[str, Any]
    idempotent_retry: bool


@dataclass(frozen=True, slots=True)
class OnboardingReviewProjection:
    state: OnboardingState
    stage_versions: dict[str, int]
    drafts: dict[str, dict[str, Any]]
    health_preview: dict[str, Any]
    warnings: list[dict[str, Any]]


class OnboardingService:
    def __init__(
        self,
        *,
        repository: OnboardingRepository,
        session_id_factory: Callable[[], str] | None = None,
        stage_applier: OnboardingStageApplier | None = None,
        completion_applier: OnboardingCompletionApplier | None = None,
    ) -> None:
        self._repository = repository
        self._session_id_factory = session_id_factory or (lambda: str(uuid.uuid4()))
        self._stage_applier = stage_applier or UnavailableOnboardingStageApplier()
        self._completion_applier = (
            completion_applier or UnavailableOnboardingCompletionApplier()
        )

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
        revising_from_final_review = (
            state.current_step == OnboardingStep.REVIEW
            and normalized_step in ONBOARDING_STEP_ORDER[:-1]
            and state.stage(normalized_step).status == OnboardingStageStatus.REVIEWED
        )
        if state.current_step != normalized_step and not revising_from_final_review:
            raise StageOutOfOrderError(
                "Only the current onboarding stage can be changed",
                current_step=(state.current_step.value if state.current_step else None),
            )
        replacement_draft = dict(draft)
        if (
            normalized_step == OnboardingStep.PROFILE
            and state.stage(OnboardingStep.PROFILE).draft.get(
                "recommendation_inputs_version"
            )
            == 1
        ):
            replacement_draft["recommendation_inputs_version"] = 1
        try:
            return await self._repository.replace_stage_draft(
                owner_user_id=owner_user_id,
                step=normalized_step,
                draft=replacement_draft,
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

    async def review_stage(
        self,
        owner_user_id: str,
        step: OnboardingStep | str,
        expected_version: int,
    ) -> OnboardingStageReview:
        normalized_step = OnboardingStep(step)
        state = await self.get_state(owner_user_id)
        stage = state.stage(normalized_step)
        if stage.status == OnboardingStageStatus.REVIEWED:
            if stage.version != expected_version:
                raise self._version_conflict(
                    state=state,
                    expected_version=expected_version,
                    current_version=stage.version,
                )
            return OnboardingStageReview(
                state=state,
                reviewed_step=normalized_step,
                idempotent_retry=True,
            )
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before reviewing a stage")
        if state.status == OnboardingStatus.COMPLETED:
            raise OnboardingCompletedError("Completed onboarding cannot be changed")
        if state.current_step != normalized_step:
            raise StageOutOfOrderError(
                "Only the current onboarding stage can be reviewed",
                current_step=(state.current_step.value if state.current_step else None),
            )
        if stage.version != expected_version:
            raise self._version_conflict(
                state=state,
                expected_version=expected_version,
                current_version=stage.version,
            )
        validated_draft = validate_stage_draft(normalized_step, stage.draft)
        self._validate_review_against_state(
            state=state,
            step=normalized_step,
            draft=validated_draft,
        )
        next_stage_draft: dict[str, Any] | None = None
        index = ONBOARDING_STEP_ORDER.index(normalized_step)
        if index < len(ONBOARDING_STEP_ORDER) - 1:
            if normalized_step == OnboardingStep.ACCOUNTS:
                profile_draft = validate_stage_draft(
                    OnboardingStep.PROFILE,
                    state.stage(OnboardingStep.PROFILE).draft,
                )
                next_stage_draft = recommended_categories_draft(
                    profile_draft=profile_draft,
                    accounts_draft=validated_draft,
                    locale=state.locale,
                )
            elif normalized_step == OnboardingStep.CATEGORIES:
                next_stage_draft = budget_draft_from_reviewed_stages(
                    state,
                    validated_draft,
                )
            else:
                next_stage_draft = default_draft_for_next_step(
                    ONBOARDING_STEP_ORDER[index + 1]
                )
        try:
            reviewed_state = await self._repository.review_stage(
                owner_user_id=owner_user_id,
                step=normalized_step,
                expected_version=expected_version,
                next_stage_draft=next_stage_draft,
            )
        except DraftVersionConflictError as exc:
            latest = await self.get_state(owner_user_id)
            raise DraftVersionConflictError(
                exc.message,
                **exc.context,
                state=latest.to_dict(),
            ) from exc
        return OnboardingStageReview(
            state=reviewed_state,
            reviewed_step=normalized_step,
            idempotent_retry=False,
        )

    @staticmethod
    def _validate_review_against_state(
        *,
        state: OnboardingState,
        step: OnboardingStep,
        draft: dict[str, Any],
    ) -> None:
        if step == OnboardingStep.ACCOUNTS:
            remaining_by_card: dict[str, float] = {}
            for installment in draft.get("installments", []):
                card_id = str(installment["credit_card_draft_id"])
                remaining_by_card[card_id] = remaining_by_card.get(card_id, 0) + float(
                    installment["remaining_amount"]
                )
            for card in draft.get("credit_cards", []):
                exposure = float(card["bank_total_exposure"])
                committed = remaining_by_card.get(str(card["draft_id"]), 0)
                if committed > exposure + 0.01:
                    raise InvalidStageDraftError(
                        "Remaining installments cannot exceed bank-displayed "
                        "card exposure",
                        credit_card_draft_id=card["draft_id"],
                        bank_total_exposure=exposure,
                        installment_remaining=committed,
                    )
            return

        if step != OnboardingStep.BUDGET:
            return
        baseline = state.stage(OnboardingStep.BASELINE).draft
        accounts = validate_stage_draft(
            OnboardingStep.ACCOUNTS,
            state.stage(OnboardingStep.ACCOUNTS).draft,
        )
        categories = validate_stage_draft(
            OnboardingStep.CATEGORIES,
            state.stage(OnboardingStep.CATEGORIES).draft,
        )
        if draft["month"] != ledger_business_date().strftime("%Y-%m"):
            raise InvalidStageDraftError(
                "Budget must begin in the current natural month",
                expected_month=ledger_business_date().strftime("%Y-%m"),
            )
        reporting_currency = str(baseline.get("reporting_currency") or "").upper()
        if str(draft["currency"]).upper() != reporting_currency:
            raise InvalidStageDraftError(
                "Budget currency must match the reporting currency",
                reporting_currency=reporting_currency,
            )
        rows = list(categories.get("categories") or [])
        parents = {
            str(row["parent_draft_id"]) for row in rows if row.get("parent_draft_id")
        }
        hierarchy_mode = categories.get("hierarchy_mode", "multi")
        allowed_ids = {
            str(row["draft_id"])
            for row in rows
            if row.get("category_type") == "expense"
            and (
                (hierarchy_mode == "single" and row.get("parent_draft_id") is None)
                or (hierarchy_mode == "multi" and str(row["draft_id"]) not in parents)
            )
        }
        requested_ids = {
            str(row["category_draft_id"])
            for row in draft.get("category_allocations") or []
        }
        if requested_ids != allowed_ids:
            raise InvalidStageDraftError(
                "Budget allocations must cover each active expense budget category",
                missing_category_draft_ids=sorted(allowed_ids - requested_ids),
                invalid_category_draft_ids=sorted(requested_ids - allowed_ids),
            )
        installment_monthly = sum(
            float(row["installment_amount"])
            for row in accounts.get("installments") or []
        )
        income = float(baseline.get("average_monthly_take_home_income") or 0)
        cap = income - float(draft["planned_monthly_savings"]) - installment_monthly
        if float(draft["ordinary_expense_budget"]) > cap + 0.01 and not draft.get(
            "negative_cash_flow_confirmed"
        ):
            raise InvalidStageDraftError(
                "Budget exceeds the ordinary expense cap and needs explicit "
                "confirmation",
                ordinary_expense_budget_cap=round(cap, 2),
                requires_negative_cash_flow_confirmation=True,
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

    async def complete(
        self,
        owner_user_id: str,
        stage_versions: Mapping[OnboardingStep | str, int],
    ) -> OnboardingCompletion:
        normalized_versions = {
            OnboardingStep(step): int(version)
            for step, version in stage_versions.items()
        }
        state = await self.get_state(owner_user_id)
        if state.status == OnboardingStatus.COMPLETED:
            return OnboardingCompletion(
                state=state,
                entity_ids_by_type=state.completion_entity_ids_by_type,
                health_snapshot=state.initial_health_snapshot or {},
                idempotent_retry=True,
            )
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before completion")
        if state.current_step != OnboardingStep.REVIEW:
            raise StageOutOfOrderError(
                "Review every onboarding stage before completion",
                current_step=(state.current_step.value if state.current_step else None),
            )
        expected_steps = set(ONBOARDING_STEP_ORDER)
        if set(normalized_versions) != expected_steps:
            raise InvalidStageDraftError(
                "Completion must include every onboarding stage version",
                missing_steps=sorted(
                    step.value for step in expected_steps - set(normalized_versions)
                ),
            )
        for step in ONBOARDING_STEP_ORDER[:-1]:
            if state.stage(step).status != OnboardingStageStatus.REVIEWED:
                raise StageOutOfOrderError(
                    "Review every onboarding stage before completion",
                    current_step=step.value,
                )
        validated_drafts = {
            step.value: validate_stage_draft(step, state.stage(step).draft)
            for step in ONBOARDING_STEP_ORDER[:-1]
        }
        self._validate_review_against_state(
            state=state,
            step=OnboardingStep.BUDGET,
            draft=validated_drafts[OnboardingStep.BUDGET.value],
        )
        health_snapshot = build_initial_health_snapshot(
            baseline=validated_drafts[OnboardingStep.BASELINE.value],
            accounts=validated_drafts[OnboardingStep.ACCOUNTS.value],
            budget=validated_drafts[OnboardingStep.BUDGET.value],
        )
        claim_token = uuid.uuid4().hex
        try:
            await self._repository.claim_completion(
                owner_user_id=owner_user_id,
                stage_versions=normalized_versions,
                claim_token=claim_token,
            )
        except DraftVersionConflictError as exc:
            latest = await self.get_state(owner_user_id)
            raise DraftVersionConflictError(
                exc.message,
                **exc.context,
                state=latest.to_dict(),
            ) from exc
        idempotency_key = (
            f"onboarding-completion:{owner_user_id}:{state.session_id or 'session'}"
        )
        try:
            entity_ids_by_type = await self._completion_applier.apply_all(
                owner_user_id=owner_user_id,
                drafts=validated_drafts,
                idempotency_key=idempotency_key,
            )
            completed_state = await self._repository.finish_completion(
                owner_user_id=owner_user_id,
                claim_token=claim_token,
                entity_ids_by_type=entity_ids_by_type,
                health_snapshot=health_snapshot,
            )
        except asyncio.CancelledError:
            await self._release_claim_safely(owner_user_id, claim_token)
            raise
        except OnboardingError:
            await self._release_claim_safely(owner_user_id, claim_token)
            raise
        except Exception as exc:
            logger.exception(
                "onboarding_completion_application_failed",
                extra={"owner_user_id": owner_user_id},
            )
            await self._release_claim_safely(owner_user_id, claim_token)
            raise StageApplicationError(
                "Unable to complete onboarding",
                reason="formal_write_failed",
            ) from exc
        return OnboardingCompletion(
            state=completed_state,
            entity_ids_by_type=entity_ids_by_type,
            health_snapshot=health_snapshot,
            idempotent_retry=False,
        )

    async def get_review_projection(
        self,
        owner_user_id: str,
    ) -> OnboardingReviewProjection:
        state = await self.get_state(owner_user_id)
        if state.status == OnboardingStatus.NOT_STARTED:
            raise OnboardingNotStartedError("Start onboarding before review")
        drafts = {
            step.value: validate_stage_draft(step, state.stage(step).draft)
            for step in ONBOARDING_STEP_ORDER[:-1]
            if state.stage(step).status
            in {OnboardingStageStatus.REVIEWED, OnboardingStageStatus.CONFIRMED}
        }
        required = {step.value for step in ONBOARDING_STEP_ORDER[:-1]}
        if set(drafts) != required:
            raise StageOutOfOrderError(
                "Review every onboarding stage before opening the final projection",
                current_step=(state.current_step.value if state.current_step else None),
            )
        health_preview = build_initial_health_snapshot(
            baseline=drafts[OnboardingStep.BASELINE.value],
            accounts=drafts[OnboardingStep.ACCOUNTS.value],
            budget=drafts[OnboardingStep.BUDGET.value],
        )
        warnings = [
            {"code": row["risk"], "severity": row["severity"]}
            for row in health_preview["risks"]
        ]
        return OnboardingReviewProjection(
            state=state,
            stage_versions={stage.step.value: stage.version for stage in state.steps},
            drafts=drafts,
            health_preview=health_preview,
            warnings=warnings,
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
    from vestry.onboarding.ledger_apply import (
        LedgerOnboardingCompletionApplier,
        LedgerOnboardingStageApplier,
    )
    from vestry.onboarding.postgres import PostgresOnboardingRepository
    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
    )

    return OnboardingService(
        repository=PostgresOnboardingRepository(),
        stage_applier=LedgerOnboardingStageApplier(
            curated_memory=get_curated_memory_service(),
        ),
        completion_applier=LedgerOnboardingCompletionApplier(
            curated_memory=get_curated_memory_service(),
        ),
    )
