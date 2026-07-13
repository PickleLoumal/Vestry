"""PostgreSQL repository for the owner-scoped onboarding state machine."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from vestry.ledger.db import session_scope
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.onboarding.errors import (
    DraftVersionConflictError,
    StageApplicationInProgressError,
)
from vestry.onboarding.models import (
    ONBOARDING_STEP_ORDER,
    OnboardingProfileFocus,
    OnboardingStage,
    OnboardingStageStatus,
    OnboardingState,
    OnboardingStatus,
    OnboardingStep,
    profile_focus_for_draft,
)

_SELECT_STATE = text(
    """
    SELECT owner_user_id, status, current_step, session_id, steps,
           locale, welcome_completed, profile_focus,
           applying_step, apply_token, apply_started_at,
           created_at, updated_at, completed_at
    FROM user_onboarding
    WHERE owner_user_id = :owner_user_id
    """
)


class PostgresOnboardingRepository:
    async def get(self, owner_user_id: str) -> OnboardingState | None:
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    _SELECT_STATE,
                    {"owner_user_id": owner_user_id},
                )
                row = result.mappings().first()
        return self._from_mapping(row) if row is not None else None

    async def start(self, *, owner_user_id: str, session_id: str) -> OnboardingState:
        initial = OnboardingState.started(
            owner_user_id=owner_user_id,
            session_id=session_id,
        )
        initial_steps = [stage.to_dict() for stage in initial.steps]
        statement = text(
            """
            INSERT INTO user_onboarding (
                owner_user_id, status, current_step, session_id, steps
            )
            VALUES (
                :owner_user_id, 'in_progress', 'profile_goals', :session_id, :steps
            )
            ON CONFLICT (owner_user_id) DO UPDATE
            SET status = 'in_progress',
                current_step = 'profile_goals',
                session_id = EXCLUDED.session_id,
                steps = EXCLUDED.steps,
                updated_at = NOW()
            WHERE user_onboarding.status = 'not_started'
            RETURNING owner_user_id, status, current_step, session_id, steps,
                      locale, welcome_completed, profile_focus,
                      applying_step, apply_token, apply_started_at,
                      created_at, updated_at, completed_at
            """
        ).bindparams(bindparam("steps", type_=JSONB))
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "session_id": session_id,
                        "steps": initial_steps,
                    },
                )
                row = result.mappings().first()
                if row is None:
                    result = await session.execute(
                        _SELECT_STATE,
                        {"owner_user_id": owner_user_id},
                    )
                    row = result.mappings().one()
        return self._from_mapping(row)

    async def save_welcome(self, *, owner_user_id: str, locale: str) -> OnboardingState:
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                current = await self._get_in_session(session, owner_user_id)
                if current is None:
                    raise LookupError("onboarding state not found")
                stage = current.stage(OnboardingStep.PROFILE_GOALS)
                preferences = dict(stage.draft.get("preferences") or {})
                desired = {
                    **stage.draft,
                    "about_me": dict(stage.draft.get("about_me") or {}),
                    "preferences": {
                        "tone": "balanced",
                        "explanation_depth": "standard",
                        **preferences,
                        "language": locale,
                    },
                    "goals": list(stage.draft.get("goals") or []),
                }
                if (
                    current.welcome_completed
                    and current.locale == locale
                    and current.profile_focus == OnboardingProfileFocus.ABOUT_ME
                    and stage.draft == desired
                ):
                    return current
                stage.draft = desired
                stage.version += 1
                statement = text(
                    """
                    UPDATE user_onboarding
                    SET locale = :locale,
                        welcome_completed = TRUE,
                        profile_focus = 'about_me',
                        steps = :steps,
                        updated_at = NOW()
                    WHERE owner_user_id = :owner_user_id
                      AND status = 'in_progress'
                      AND current_step = 'profile_goals'
                      AND apply_token IS NULL
                    RETURNING owner_user_id, status, current_step, session_id, steps,
                              locale, welcome_completed, profile_focus,
                              applying_step, apply_token, apply_started_at,
                              created_at, updated_at, completed_at
                    """
                ).bindparams(bindparam("steps", type_=JSONB))
                result = await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "locale": locale,
                        "steps": [item.to_dict() for item in current.steps],
                    },
                )
                row = result.mappings().one()
        return self._from_mapping(row)

    async def replace_stage_draft(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                current = await self._get_in_session(session, owner_user_id)
                if current is None:
                    raise LookupError("onboarding state not found")
                stage = current.stage(step)
                if current.apply_token is not None:
                    raise StageApplicationInProgressError(
                        "The current onboarding stage is being confirmed",
                        current_step=step.value,
                    )
                if stage.version != expected_version:
                    raise self._version_conflict(expected_version, stage.version)
                updated_steps = [deepcopy(item) for item in current.steps]
                updated_stage = updated_steps[ONBOARDING_STEP_ORDER.index(step)]
                updated_stage.draft = deepcopy(draft)
                updated_stage.version += 1
                row = await self._update_steps(
                    session=session,
                    owner_user_id=owner_user_id,
                    step=step,
                    expected_version=expected_version,
                    expected_stage_status=OnboardingStageStatus.DRAFT,
                    steps=updated_steps,
                    status=current.status,
                    current_step=current.current_step,
                    completed_at=current.completed_at,
                )
                if row is None:
                    latest = await self._get_in_session(session, owner_user_id)
                    if latest is not None and latest.apply_token is not None:
                        raise StageApplicationInProgressError(
                            "The current onboarding stage is being confirmed",
                            current_step=step.value,
                        )
                    current_version = (
                        latest.stage(step).version if latest is not None else -1
                    )
                    raise self._version_conflict(expected_version, current_version)
        return self._from_mapping(row)

    async def claim_stage_application(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        claim_token: str,
    ) -> OnboardingState:
        index = ONBOARDING_STEP_ORDER.index(step)
        statement = text(
            f"""
            UPDATE user_onboarding
            SET applying_step = :step,
                apply_token = :claim_token,
                apply_started_at = NOW(),
                updated_at = NOW()
            WHERE owner_user_id = :owner_user_id
              AND status = 'in_progress'
              AND current_step = :step
              AND (steps -> {index} ->> 'version')::integer = :expected_version
              AND steps -> {index} ->> 'status' = 'draft'
              AND (
                    apply_token IS NULL
                    OR apply_started_at < NOW() - make_interval(secs => 300)
                  )
            RETURNING owner_user_id, status, current_step, session_id, steps,
                      locale, welcome_completed, profile_focus,
                      applying_step, apply_token, apply_started_at,
                      created_at, updated_at, completed_at
            """
        )
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "step": step.value,
                        "expected_version": expected_version,
                        "claim_token": claim_token,
                    },
                )
                row = result.mappings().first()
                if row is None:
                    latest = await self._get_in_session(session, owner_user_id)
                    if latest is not None and latest.apply_token is not None:
                        raise StageApplicationInProgressError(
                            "The current onboarding stage is being confirmed",
                            current_step=(
                                latest.current_step.value
                                if latest.current_step is not None
                                else None
                            ),
                        )
                    current_version = (
                        latest.stage(step).version if latest is not None else -1
                    )
                    raise self._version_conflict(expected_version, current_version)
        return self._from_mapping(row)

    async def release_stage_application(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
    ) -> None:
        statement = text(
            """
            UPDATE user_onboarding
            SET applying_step = NULL,
                apply_token = NULL,
                apply_started_at = NULL,
                updated_at = NOW()
            WHERE owner_user_id = :owner_user_id
              AND apply_token = :claim_token
            """
        )
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "claim_token": claim_token,
                    },
                )

    async def confirm_stage(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        claim_token: str,
        created_entity_ids: list[str],
        confirmed_draft: dict[str, Any] | None = None,
        next_stage_draft: dict[str, Any] | None = None,
    ) -> OnboardingState:
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                current = await self._get_in_session(session, owner_user_id)
                if current is None:
                    raise LookupError("onboarding state not found")
                stage = current.stage(step)
                if stage.version != expected_version:
                    raise self._version_conflict(expected_version, stage.version)
                updated_steps = [deepcopy(item) for item in current.steps]
                index = ONBOARDING_STEP_ORDER.index(step)
                updated_stage = updated_steps[index]
                updated_stage.status = OnboardingStageStatus.CONFIRMED
                updated_stage.confirmed_entity_ids = list(created_entity_ids)
                if confirmed_draft is not None:
                    updated_stage.draft = deepcopy(confirmed_draft)

                completed_at = current.completed_at
                if index == len(ONBOARDING_STEP_ORDER) - 1:
                    status = OnboardingStatus.COMPLETED
                    current_step = None
                    completed_at_sql = "NOW()"
                else:
                    status = OnboardingStatus.IN_PROGRESS
                    current_step = ONBOARDING_STEP_ORDER[index + 1]
                    next_stage = updated_steps[index + 1]
                    next_stage.status = OnboardingStageStatus.DRAFT
                    if next_stage_draft is not None:
                        next_stage.draft = deepcopy(next_stage_draft)
                    completed_at_sql = ":completed_at"

                row = await self._update_steps(
                    session=session,
                    owner_user_id=owner_user_id,
                    step=step,
                    expected_version=expected_version,
                    expected_stage_status=OnboardingStageStatus.DRAFT,
                    steps=updated_steps,
                    status=status,
                    current_step=current_step,
                    completed_at=completed_at,
                    completed_at_sql=completed_at_sql,
                    expected_claim_token=claim_token,
                    clear_claim=True,
                )
                if row is None:
                    latest = await self._get_in_session(session, owner_user_id)
                    if latest is not None and latest.apply_token != claim_token:
                        raise StageApplicationInProgressError(
                            "The onboarding confirmation claim is no longer active",
                            current_step=step.value,
                        )
                    current_version = (
                        latest.stage(step).version if latest is not None else -1
                    )
                    raise self._version_conflict(expected_version, current_version)
        return self._from_mapping(row)

    async def _get_in_session(
        self,
        session,
        owner_user_id: str,
    ) -> OnboardingState | None:
        result = await session.execute(
            _SELECT_STATE,
            {"owner_user_id": owner_user_id},
        )
        row = result.mappings().first()
        return self._from_mapping(row) if row is not None else None

    async def _update_steps(
        self,
        *,
        session,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        expected_stage_status: OnboardingStageStatus,
        steps: list[OnboardingStage],
        status: OnboardingStatus,
        current_step: OnboardingStep | None,
        completed_at,
        completed_at_sql: str = ":completed_at",
        expected_claim_token: str | None = None,
        clear_claim: bool = False,
    ):
        index = ONBOARDING_STEP_ORDER.index(step)
        claim_set_sql = (
            ", applying_step = NULL, apply_token = NULL, apply_started_at = NULL"
            if clear_claim
            else ""
        )
        claim_where_sql = (
            "AND apply_token = :expected_claim_token "
            "AND applying_step = :expected_current_step"
            if expected_claim_token is not None
            else "AND apply_token IS NULL"
        )
        statement = text(
            f"""
            UPDATE user_onboarding
            SET steps = :steps,
                status = :status,
                current_step = :current_step,
                profile_focus = :profile_focus,
                completed_at = {completed_at_sql},
                updated_at = NOW(){claim_set_sql}
            WHERE owner_user_id = :owner_user_id
              AND status = 'in_progress'
              AND current_step = :expected_current_step
              AND (steps -> {index} ->> 'version')::integer = :expected_version
              AND steps -> {index} ->> 'status' = :expected_stage_status
              {claim_where_sql}
            RETURNING owner_user_id, status, current_step, session_id, steps,
                      locale, welcome_completed, profile_focus,
                      applying_step, apply_token, apply_started_at,
                      created_at, updated_at, completed_at
            """
        ).bindparams(bindparam("steps", type_=JSONB))
        result = await session.execute(
            statement,
            {
                "steps": [stage.to_dict() for stage in steps],
                "status": status.value,
                "current_step": current_step.value if current_step else None,
                "profile_focus": profile_focus_for_draft(steps[0].draft).value,
                "completed_at": completed_at,
                "owner_user_id": owner_user_id,
                "expected_current_step": step.value,
                "expected_version": expected_version,
                "expected_stage_status": expected_stage_status.value,
                "expected_claim_token": expected_claim_token,
            },
        )
        return result.mappings().first()

    @staticmethod
    def _version_conflict(
        expected_version: int,
        current_version: int,
    ) -> DraftVersionConflictError:
        return DraftVersionConflictError(
            "Draft was updated by another request",
            expected_version=expected_version,
            current_version=current_version,
        )

    @staticmethod
    def _from_mapping(row) -> OnboardingState:
        raw_steps = row["steps"]
        if isinstance(raw_steps, str):
            raw_steps = json.loads(raw_steps)
        stages = [
            OnboardingStage(
                step=OnboardingStep(item["step"]),
                status=OnboardingStageStatus(item["status"]),
                draft=dict(item.get("draft") or {}),
                version=int(item.get("version") or 0),
                confirmed_entity_ids=[
                    str(value) for value in item.get("confirmed_entity_ids") or []
                ],
            )
            for item in raw_steps
        ]
        current_step = row["current_step"]
        return OnboardingState(
            owner_user_id=str(row["owner_user_id"]),
            status=OnboardingStatus(row["status"]),
            current_step=OnboardingStep(current_step) if current_step else None,
            session_id=str(row["session_id"]) if row["session_id"] else None,
            steps=stages,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            applying_step=(
                OnboardingStep(row["applying_step"])
                if row.get("applying_step")
                else None
            ),
            apply_token=(str(row["apply_token"]) if row.get("apply_token") else None),
            apply_started_at=row.get("apply_started_at"),
            locale=(str(row["locale"]) if row.get("locale") else None),
            welcome_completed=bool(row.get("welcome_completed", False)),
            profile_focus=OnboardingProfileFocus(
                row.get("profile_focus") or OnboardingProfileFocus.ABOUT_ME.value
            ),
        )
