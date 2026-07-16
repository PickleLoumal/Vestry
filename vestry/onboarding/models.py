"""Domain values for the recoverable onboarding state machine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class OnboardingStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class OnboardingStep(StrEnum):
    BASELINE = "baseline"
    PROFILE = "profile"
    # Kept solely so existing completed rows remain readable. New sessions never
    # include this stage and no migration rewrites historical onboarding state.
    PROFILE_GOALS = "profile_goals"
    ACCOUNTS = "accounts"
    CATEGORIES = "categories"
    BUDGET = "budget"
    REVIEW = "review"


ONBOARDING_STEP_ORDER: tuple[OnboardingStep, ...] = (
    OnboardingStep.BASELINE,
    OnboardingStep.PROFILE,
    OnboardingStep.ACCOUNTS,
    OnboardingStep.CATEGORIES,
    OnboardingStep.BUDGET,
    OnboardingStep.REVIEW,
)


class OnboardingStageStatus(StrEnum):
    PENDING = "pending"
    DRAFT = "draft"
    REVIEWED = "reviewed"
    CONFIRMED = "confirmed"


class OnboardingProfileFocus(StrEnum):
    ABOUT_ME = "about_me"
    STYLE = "style"
    GOALS = "goals"
    PROFILE_READY = "profile_ready"


def profile_focus_for_draft(draft: dict[str, Any]) -> OnboardingProfileFocus:
    about_me = draft.get("about_me")
    preferred_name = (
        about_me.get("preferred_name") if isinstance(about_me, dict) else None
    )
    if not isinstance(preferred_name, str) or not preferred_name.strip():
        return OnboardingProfileFocus.ABOUT_ME

    preferences = draft.get("preferences")
    risk_posture = (
        preferences.get("risk_posture") if isinstance(preferences, dict) else None
    )
    if risk_posture not in {"conservative", "balanced", "growth"}:
        return OnboardingProfileFocus.STYLE

    goals = draft.get("goals")
    if not isinstance(goals, list) or not goals or len(goals) > 3:
        return OnboardingProfileFocus.GOALS
    for goal in goals:
        if not isinstance(goal, dict):
            return OnboardingProfileFocus.GOALS
        metric = goal.get("primary_metric")
        if (
            not isinstance(goal.get("title"), str)
            or not goal["title"].strip()
            or not isinstance(goal.get("target_date"), str)
            or not goal["target_date"].strip()
            or not isinstance(metric, dict)
            or isinstance(metric.get("target_value"), bool)
            or not isinstance(metric.get("target_value"), int | float)
            or not isinstance(metric.get("unit"), str)
            or not metric["unit"].strip()
        ):
            return OnboardingProfileFocus.GOALS
    return OnboardingProfileFocus.PROFILE_READY


def profile_section_completion(draft: dict[str, Any]) -> dict[str, float]:
    about_me = draft.get("about_me")
    preferred_name = (
        about_me.get("preferred_name") if isinstance(about_me, dict) else None
    )
    about_completion = float(
        isinstance(preferred_name, str) and bool(preferred_name.strip())
    )

    preferences = draft.get("preferences")
    preference_values = (
        [
            preferences.get("language"),
            preferences.get("tone"),
            preferences.get("explanation_depth"),
            preferences.get("risk_posture"),
        ]
        if isinstance(preferences, dict)
        else []
    )
    style_completion = (
        sum(
            isinstance(value, str) and bool(value.strip())
            for value in preference_values
        )
        / 4
    )

    goals = draft.get("goals")
    first_goal = goals[0] if isinstance(goals, list) and goals else {}
    metric = first_goal.get("primary_metric") if isinstance(first_goal, dict) else {}
    goal_values = [
        first_goal.get("title") if isinstance(first_goal, dict) else None,
        metric.get("target_value") if isinstance(metric, dict) else None,
        metric.get("unit") if isinstance(metric, dict) else None,
        first_goal.get("target_date") if isinstance(first_goal, dict) else None,
    ]
    goals_completion = (
        sum(
            value is not None and (not isinstance(value, str) or bool(value.strip()))
            for value in goal_values
        )
        / 4
    )

    return {
        "about_me": about_completion,
        "style": style_completion,
        "goals": goals_completion,
        "accounts": 0.0,
        "categories": 0.0,
        "budget": 0.0,
    }


@dataclass(slots=True)
class OnboardingStage:
    step: OnboardingStep
    status: OnboardingStageStatus = OnboardingStageStatus.PENDING
    draft: dict[str, Any] = field(default_factory=dict)
    version: int = 0
    confirmed_entity_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step.value,
            "status": self.status.value,
            "draft": self.draft,
            "version": self.version,
            "confirmed_entity_ids": list(self.confirmed_entity_ids),
        }


@dataclass(slots=True)
class OnboardingState:
    owner_user_id: str
    status: OnboardingStatus
    current_step: OnboardingStep | None
    session_id: str | None
    steps: list[OnboardingStage]
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    applying_step: OnboardingStep | None = None
    apply_token: str | None = None
    apply_started_at: datetime | None = None
    locale: str | None = None
    welcome_completed: bool = False
    profile_focus: OnboardingProfileFocus = OnboardingProfileFocus.ABOUT_ME
    completion_entity_ids_by_type: dict[str, list[str]] = field(default_factory=dict)
    initial_health_snapshot: dict[str, Any] | None = None

    @classmethod
    def not_started(cls, owner_user_id: str) -> OnboardingState:
        return cls(
            owner_user_id=owner_user_id,
            status=OnboardingStatus.NOT_STARTED,
            current_step=OnboardingStep.BASELINE,
            session_id=None,
            steps=[OnboardingStage(step=step) for step in ONBOARDING_STEP_ORDER],
        )

    @classmethod
    def started(
        cls,
        *,
        owner_user_id: str,
        session_id: str,
        now: datetime | None = None,
    ) -> OnboardingState:
        timestamp = now or datetime.now(UTC)
        stages = [OnboardingStage(step=step) for step in ONBOARDING_STEP_ORDER]
        stages[0].status = OnboardingStageStatus.DRAFT
        next(
            stage for stage in stages if stage.step == OnboardingStep.PROFILE
        ).draft = {"recommendation_inputs_version": 1}
        return cls(
            owner_user_id=owner_user_id,
            status=OnboardingStatus.IN_PROGRESS,
            current_step=OnboardingStep.BASELINE,
            session_id=session_id,
            steps=stages,
            created_at=timestamp,
            updated_at=timestamp,
        )

    def stage(self, step: OnboardingStep) -> OnboardingStage:
        return next(stage for stage in self.steps if stage.step == step)

    def to_dict(self) -> dict[str, Any]:
        from vestry.onboarding.progress import build_onboarding_form_progress

        def serialize_timestamp(value: datetime | None) -> str | None:
            return value.isoformat() if value is not None else None

        profile_stage = next(
            (
                stage
                for stage in self.steps
                if stage.step in {OnboardingStep.PROFILE, OnboardingStep.PROFILE_GOALS}
            ),
            None,
        )
        profile_draft = profile_stage.draft if profile_stage is not None else {}
        return {
            "status": self.status.value,
            "current_step": self.current_step.value if self.current_step else None,
            "session_id": self.session_id,
            "steps": [stage.to_dict() for stage in self.steps],
            "created_at": serialize_timestamp(self.created_at),
            "updated_at": serialize_timestamp(self.updated_at),
            "completed_at": serialize_timestamp(self.completed_at),
            "locale": self.locale,
            "welcome_completed": self.welcome_completed,
            "profile_focus": self.profile_focus.value,
            "section_completion": profile_section_completion(profile_draft),
            "form_progress": build_onboarding_form_progress(self),
            "completion_entity_ids_by_type": {
                key: list(values)
                for key, values in self.completion_entity_ids_by_type.items()
            },
            "initial_health_snapshot": self.initial_health_snapshot,
        }
