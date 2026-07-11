"""Idempotent adapters from confirmed onboarding drafts to product stores."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.onboarding.models import OnboardingStep

logger = logging.getLogger(__name__)

_CREDIT_CARD_PROFILE_FIELDS = (
    "issuer",
    "credit_limit",
    "statement_day",
    "payment_due_day",
    "grace_period_days",
    "autopay_mode",
    "minimum_payment_rule",
    "minimum_payment_fixed_amount",
    "default_funding_account_id",
)


class LedgerOnboardingStageApplier:
    """Apply each stage through existing repositories with retry-safe identities."""

    def __init__(
        self,
        *,
        curated_memory: Any | None = None,
        goal_repository_factory: Callable[..., Any] = LedgerGoalRepository,
        ledger_repository_factory: Callable[..., Any] = LedgerRepository,
        account_repository_factory: Callable[..., Any] = LedgerAccountRepository,
        category_repository_factory: Callable[..., Any] = LedgerCategoryRepository,
        budget_repository_factory: Callable[..., Any] = LedgerBudgetRepository,
    ) -> None:
        self._curated_memory = curated_memory
        self._goal_repository_factory = goal_repository_factory
        self._ledger_repository_factory = ledger_repository_factory
        self._account_repository_factory = account_repository_factory
        self._category_repository_factory = category_repository_factory
        self._budget_repository_factory = budget_repository_factory

    async def apply(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        draft: dict[str, Any],
        idempotency_key: str,
    ) -> list[str]:
        with ledger_owner_scope(owner_user_id):
            if step == OnboardingStep.PROFILE_GOALS:
                return await self._apply_profile_goals(
                    owner_user_id=owner_user_id,
                    draft=draft,
                    idempotency_key=idempotency_key,
                )
            if step == OnboardingStep.ACCOUNTS:
                return await self._apply_accounts(
                    owner_user_id=owner_user_id,
                    draft=draft,
                )
            if step == OnboardingStep.CATEGORIES:
                return await self._apply_categories(
                    owner_user_id=owner_user_id,
                    draft=draft,
                )
            if step == OnboardingStep.BUDGET:
                return await self._apply_budget(
                    owner_user_id=owner_user_id,
                    draft=draft,
                )
        raise ValueError(f"unsupported onboarding step {step.value!r}")

    async def _apply_profile_goals(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
        idempotency_key: str,
    ) -> list[str]:
        goal_repo = self._goal_repository_factory(owner_user_id=owner_user_id)
        existing_goals = await goal_repo.list(active_only=False)
        existing_by_key = {
            str((goal.get("metadata") or {}).get("onboarding_idempotency_key")): goal
            for goal in existing_goals
            if (goal.get("metadata") or {}).get("onboarding_idempotency_key")
        }
        curated = self._curated_memory
        memory = None
        created_memory = None
        created_goal_ids: list[str] = []
        try:
            # The confirmed onboarding draft is canonical. Curated memory is an
            # optional projection, so onboarding remains usable when that feature
            # is disabled. When present, write it before goals so a memory failure
            # cannot leave active goal rows behind.
            if curated is not None:
                try:
                    existing_memories = await curated.list_for_user(
                        user_id=owner_user_id,
                        memory_type="user_profile",
                        limit=100,
                    )
                    memory = next(
                        (
                            item
                            for item in existing_memories
                            if item.source_session_id == idempotency_key
                        ),
                        None,
                    )
                    if memory is None:
                        preferences = draft["preferences"]
                        memory = await curated.write(
                            user_id=owner_user_id,
                            memory_type="user_profile",
                            title="Onboarding communication and risk profile",
                            body=json.dumps(
                                preferences,
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            source="user_edit",
                            source_session_id=idempotency_key,
                            confidence=1.0,
                        )
                        created_memory = memory
                except Exception:
                    # The confirmed onboarding row remains the authoritative
                    # profile and is injected into later chats even when the
                    # optional curated-memory projection is unavailable.
                    memory = None
                    created_memory = None
                    logger.exception(
                        "onboarding_memory_projection_failed",
                        extra={"owner_user_id": owner_user_id},
                    )

            goal_ids: list[str] = []
            for payload in draft["goals"]:
                goal_payload = dict(payload)
                metadata = dict(goal_payload.get("metadata") or {})
                draft_id = str(metadata.get("onboarding_draft_id") or "goal")
                goal_key = f"{idempotency_key}:goal:{draft_id}"
                metadata["onboarding_idempotency_key"] = goal_key
                goal_payload["metadata"] = metadata
                existing = existing_by_key.get(goal_key)
                if existing is None:
                    existing = await goal_repo.create(goal_payload)
                    existing_by_key[goal_key] = existing
                    created_goal_ids.append(str(existing["id"]))
                elif existing.get("status") == "archived":
                    existing = await goal_repo.update(
                        str(existing["id"]),
                        goal_payload,
                    )
                    if existing is None:
                        raise RuntimeError("onboarding goal could not be restored")
                goal_ids.append(str(existing["id"]))
        except Exception:
            for goal_id in reversed(created_goal_ids):
                try:
                    await goal_repo.update(goal_id, {"status": "archived"})
                except Exception:
                    logger.exception(
                        "onboarding_goal_compensation_failed",
                        extra={"owner_user_id": owner_user_id, "goal_id": goal_id},
                    )
            if curated is not None and created_memory is not None:
                try:
                    await curated.delete(
                        user_id=owner_user_id,
                        memory_id=created_memory.id,
                    )
                except Exception:
                    logger.exception(
                        "onboarding_memory_compensation_failed",
                        extra={"owner_user_id": owner_user_id},
                    )
            raise

        memory_ids = [str(memory.id)] if memory is not None else []
        return [*memory_ids, *goal_ids]

    async def _apply_accounts(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
    ) -> list[str]:
        ledger_repo = self._ledger_repository_factory(owner_user_id=owner_user_id)
        ledger_id = await ledger_repo.ensure_primary_ledger()
        updated = await ledger_repo.update_ledger(
            str(ledger_id),
            reporting_currency=draft["reporting_currency"],
        )
        if updated is None:
            raise RuntimeError("primary ledger could not be updated")

        account_repo = self._account_repository_factory(owner_user_id=owner_user_id)
        existing_accounts = await account_repo.get_all_accounts()
        existing_by_name = {
            str(account["name"]).strip().casefold(): account
            for account in existing_accounts
        }
        account_ids: list[str] = []
        for payload in draft["accounts"]:
            account_payload = dict(payload)
            account_payload.pop("draft_id", None)
            name_key = str(account_payload["name"]).strip().casefold()
            existing = existing_by_name.get(name_key)
            if existing is not None:
                self._assert_account_matches(existing, account_payload)
            else:
                liability_subtype = account_payload.get("subtype") in {
                    "credit_card",
                    "loan",
                    "line_of_credit",
                }
                if (
                    account_payload.get("account_type") == "liability"
                    or liability_subtype
                ):
                    account_payload["opening_balance"] = -abs(
                        float(account_payload.get("opening_balance") or 0)
                    )
                existing = await account_repo.create_account(**account_payload)
                existing_by_name[name_key] = existing
            account_ids.append(str(existing["id"]))
        return account_ids

    @staticmethod
    def _assert_account_matches(
        existing: dict[str, Any],
        expected: dict[str, Any],
    ) -> None:
        expected_type = expected.get("account_type")
        if expected.get("subtype") in {
            "credit_card",
            "loan",
            "line_of_credit",
        }:
            expected_type = "liability"
        opening_balance = float(expected.get("opening_balance") or 0)
        if expected_type == "liability":
            opening_balance = -abs(opening_balance)
        comparisons = {
            "type": expected.get("account_type"),
            "subtype": expected.get("subtype"),
            "currency_code": str(expected.get("currency_code") or "").upper(),
            "current_balance": opening_balance,
            "include_net_worth": bool(expected.get("include_net_worth", True)),
            "notes": expected.get("notes"),
            "card_network": expected.get("card_network") or "generic",
            "card_last4": expected.get("card_last4"),
        }
        comparisons["type"] = expected_type
        for field, value in comparisons.items():
            actual = existing.get(field)
            if isinstance(value, float) and actual is not None:
                matches = abs(float(actual) - value) < 1e-9
            else:
                matches = actual == value
            if not matches:
                raise ValueError(
                    f"existing account {expected['name']!r} conflicts on {field}"
                )
        expected_credit_card = dict(expected.get("credit_card") or {})
        actual_credit_card = dict(existing.get("credit_card") or {})
        for field in _CREDIT_CARD_PROFILE_FIELDS:
            expected_value = expected_credit_card.get(field)
            actual_value = actual_credit_card.get(field)
            if isinstance(expected_value, (int, float)) and actual_value is not None:
                matches = abs(float(actual_value) - float(expected_value)) < 1e-9
            else:
                matches = actual_value == expected_value
            if not matches:
                raise ValueError(
                    f"existing account {expected['name']!r} conflicts on "
                    f"credit_card.{field}"
                )

    async def _apply_categories(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
    ) -> list[str]:
        category_repo = self._category_repository_factory(owner_user_id=owner_user_id)
        existing_categories = await category_repo.list_categories()
        existing_by_identity = {
            (
                str(row["type"]),
                str(row["parent_id"]) if row.get("parent_id") else None,
                str(row["name"]).strip().casefold(),
            ): row
            for row in existing_categories
        }
        rows = list(draft["categories"])
        entity_by_draft_id: dict[str, str] = {}
        unresolved = list(rows)
        while unresolved:
            progress = False
            for row in list(unresolved):
                parent_draft_id = row.get("parent_draft_id")
                if parent_draft_id and parent_draft_id not in entity_by_draft_id:
                    continue
                parent_id = (
                    entity_by_draft_id[parent_draft_id]
                    if parent_draft_id
                    else None
                )
                identity = (
                    str(row["category_type"]),
                    parent_id,
                    str(row["name"]).strip().casefold(),
                )
                existing = existing_by_identity.get(identity)
                if existing is None:
                    existing = await category_repo.create(
                        name=row["name"],
                        category_type=row["category_type"],
                        parent_id=parent_id,
                        notes=row.get("notes"),
                        icon_key=row.get("icon_key"),
                    )
                    existing_by_identity[identity] = existing
                entity_by_draft_id[str(row["draft_id"])] = str(existing["id"])
                unresolved.remove(row)
                progress = True
            if not progress:
                raise ValueError("category draft contains an unresolved parent cycle")
        return [entity_by_draft_id[str(row["draft_id"])] for row in rows]

    async def _apply_budget(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
    ) -> list[str]:
        budget_repo = self._budget_repository_factory(owner_user_id=owner_user_id)
        await budget_repo.save_plan(
            scope=draft["scope"],
            month=draft["month"],
            total_amount=draft["total_amount"],
            currency=draft["currency"],
            allocations=draft["allocations"],
            tag_allocations=draft["tag_allocations"],
        )
        return [f"budget-plan:{draft['month']}:from_month"]
