"""PostgreSQL persistence for the form-driven onboarding lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from vestry.ledger.db import session_scope
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.onboarding.errors import (
    DraftVersionConflictError,
    StageApplicationInProgressError,
)
from vestry.onboarding.models import OnboardingState, OnboardingStatus, OnboardingStep

_COLUMNS = """
owner_user_id, status, current_step, version, draft,
apply_token, apply_started_at, completion_entity_ids_by_type,
initial_health_snapshot, created_at, updated_at, completed_at
"""


class PostgresOnboardingRepository:
    async def get(self, owner_user_id: str) -> OnboardingState | None:
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    text(
                        f"SELECT {_COLUMNS} FROM user_onboarding "
                        "WHERE owner_user_id = :owner_user_id"
                    ),
                    {"owner_user_id": owner_user_id},
                )
                row = result.mappings().first()
        return self._from_mapping(row) if row is not None else None

    async def start(self, *, owner_user_id: str) -> OnboardingState:
        statement = text(
            f"""
            INSERT INTO user_onboarding (
                owner_user_id, status, current_step, version, draft
            ) VALUES (
                :owner_user_id, 'in_progress', 'profile-setup', 0, '{{}}'::jsonb
            )
            ON CONFLICT (owner_user_id) DO UPDATE
            SET status = 'in_progress',
                current_step = 'profile-setup',
                updated_at = NOW()
            WHERE user_onboarding.status = 'not_started'
            RETURNING {_COLUMNS}
            """
        )
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    statement, {"owner_user_id": owner_user_id}
                )
                row = result.mappings().first()
                if row is None:
                    result = await session.execute(
                        text(
                            f"SELECT {_COLUMNS} FROM user_onboarding "
                            "WHERE owner_user_id = :owner_user_id"
                        ),
                        {"owner_user_id": owner_user_id},
                    )
                    row = result.mappings().one()
        return self._from_mapping(row)

    async def replace_draft(
        self,
        *,
        owner_user_id: str,
        current_step: OnboardingStep,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        statement = text(
            f"""
            UPDATE user_onboarding
            SET current_step = :current_step,
                draft = :draft,
                version = version + 1,
                updated_at = NOW()
            WHERE owner_user_id = :owner_user_id
              AND status = 'in_progress'
              AND version = :expected_version
              AND apply_token IS NULL
            RETURNING {_COLUMNS}
            """
        ).bindparams(bindparam("draft", type_=JSONB))
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "current_step": current_step.value,
                        "draft": draft,
                        "expected_version": expected_version,
                    },
                )
                row = result.mappings().first()
                if row is None:
                    current = await self._get_in_session(session, owner_user_id)
                    if current is not None and current.apply_token is not None:
                        raise StageApplicationInProgressError(
                            "Onboarding completion is in progress"
                        )
                    raise self._version_conflict(expected_version, current)
        return self._from_mapping(row)

    async def claim_completion(
        self,
        *,
        owner_user_id: str,
        expected_version: int,
        claim_token: str,
    ) -> OnboardingState:
        stale_before = datetime.now(UTC) - timedelta(minutes=5)
        statement = text(
            f"""
            UPDATE user_onboarding
            SET apply_token = :claim_token,
                apply_started_at = NOW(),
                updated_at = NOW()
            WHERE owner_user_id = :owner_user_id
              AND status = 'in_progress'
              AND current_step = 'review'
              AND version = :expected_version
              AND (apply_token IS NULL OR apply_started_at < :stale_before)
            RETURNING {_COLUMNS}
            """
        )
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "expected_version": expected_version,
                        "claim_token": claim_token,
                        "stale_before": stale_before,
                    },
                )
                row = result.mappings().first()
                if row is None:
                    current = await self._get_in_session(session, owner_user_id)
                    if (
                        current is not None
                        and current.apply_token is not None
                        and current.apply_started_at is not None
                        and current.apply_started_at >= stale_before
                    ):
                        raise StageApplicationInProgressError(
                            "Onboarding completion is in progress"
                        )
                    raise self._version_conflict(expected_version, current)
        return self._from_mapping(row)

    async def finish_completion(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
        entity_ids_by_type: dict[str, list[str]],
        health_snapshot: dict[str, Any],
    ) -> OnboardingState:
        statement = text(
            f"""
            UPDATE user_onboarding
            SET status = 'completed',
                current_step = NULL,
                apply_token = NULL,
                apply_started_at = NULL,
                completion_entity_ids_by_type = :entity_ids,
                initial_health_snapshot = :health_snapshot,
                completed_at = NOW(),
                updated_at = NOW()
            WHERE owner_user_id = :owner_user_id
              AND apply_token = :claim_token
            RETURNING {_COLUMNS}
            """
        ).bindparams(
            bindparam("entity_ids", type_=JSONB),
            bindparam("health_snapshot", type_=JSONB),
        )
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                result = await session.execute(
                    statement,
                    {
                        "owner_user_id": owner_user_id,
                        "claim_token": claim_token,
                        "entity_ids": entity_ids_by_type,
                        "health_snapshot": health_snapshot,
                    },
                )
                row = result.mappings().first()
                if row is None:
                    raise StageApplicationInProgressError(
                        "The onboarding completion claim is no longer active"
                    )
        return self._from_mapping(row)

    async def release_completion(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
    ) -> None:
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                await session.execute(
                    text(
                        """
                        UPDATE user_onboarding
                        SET apply_token = NULL,
                            apply_started_at = NULL,
                            updated_at = NOW()
                        WHERE owner_user_id = :owner_user_id
                          AND apply_token = :claim_token
                        """
                    ),
                    {"owner_user_id": owner_user_id, "claim_token": claim_token},
                )

    async def _get_in_session(
        self, session: Any, owner_user_id: str
    ) -> OnboardingState | None:
        result = await session.execute(
            text(
                f"SELECT {_COLUMNS} FROM user_onboarding "
                "WHERE owner_user_id = :owner_user_id FOR UPDATE"
            ),
            {"owner_user_id": owner_user_id},
        )
        row = result.mappings().first()
        return self._from_mapping(row) if row is not None else None

    @staticmethod
    def _version_conflict(
        expected_version: int,
        current: OnboardingState | None,
    ) -> DraftVersionConflictError:
        return DraftVersionConflictError(
            "Onboarding was updated by another request",
            expected_version=expected_version,
            current_version=current.version if current is not None else -1,
            state=current.to_dict() if current is not None else None,
        )

    @staticmethod
    def _from_mapping(row: Any) -> OnboardingState:
        return OnboardingState(
            owner_user_id=str(row["owner_user_id"]),
            status=OnboardingStatus(row["status"]),
            current_step=(
                OnboardingStep(row["current_step"]) if row["current_step"] else None
            ),
            version=int(row["version"]),
            draft=dict(row["draft"] or {}),
            apply_token=row["apply_token"],
            apply_started_at=row["apply_started_at"],
            completion_entity_ids_by_type={
                str(key): [str(value) for value in values]
                for key, values in dict(
                    row["completion_entity_ids_by_type"] or {}
                ).items()
            },
            initial_health_snapshot=(
                dict(row["initial_health_snapshot"])
                if row["initial_health_snapshot"] is not None
                else None
            ),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )
