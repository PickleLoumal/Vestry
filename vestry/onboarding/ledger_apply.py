"""Idempotent adapters from confirmed onboarding drafts to product stores."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import session_scope
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.onboarding.models import OnboardingStep
from vestry.presentation.schemas.goals import GoalCreateRequest

logger = logging.getLogger(__name__)

_CREDIT_CARD_PROFILE_FIELDS = (
    "issuer",
    "credit_limit",
    "statement_day",
    "payment_due_day",
    "autopay_mode",
    "minimum_payment_rule",
    "minimum_payment_fixed_amount",
    "default_funding_account_id",
    "repayment_behavior",
    "apr",
    "planned_monthly_payment",
)


class LedgerOnboardingCompletionApplier:
    """Apply the reviewed snapshot in a stable, retry-safe object order."""

    def __init__(
        self,
        *,
        curated_memory: Any | None = None,
        ledger_repository_factory: Callable[..., Any] = LedgerRepository,
        account_repository_factory: Callable[..., Any] = LedgerAccountRepository,
        installment_repository_factory: Callable[..., Any] = (
            LedgerInstallmentRepository
        ),
        category_repository_factory: Callable[..., Any] = LedgerCategoryRepository,
        budget_repository_factory: Callable[..., Any] = LedgerBudgetRepository,
        subscription_repository_factory: Callable[..., Any] = (
            LedgerSubscriptionRepository
        ),
    ) -> None:
        self._curated_memory = curated_memory
        self._ledger_repository_factory = ledger_repository_factory
        self._account_repository_factory = account_repository_factory
        self._installment_repository_factory = installment_repository_factory
        self._category_repository_factory = category_repository_factory
        self._budget_repository_factory = budget_repository_factory
        self._subscription_repository_factory = subscription_repository_factory

    async def apply_all(
        self,
        *,
        owner_user_id: str,
        drafts: dict[str, dict[str, Any]],
        idempotency_key: str,
    ) -> dict[str, list[str]]:
        baseline = drafts[OnboardingStep.BASELINE.value]
        profile = drafts[OnboardingStep.PROFILE.value]
        accounts = drafts[OnboardingStep.ACCOUNTS.value]
        categories = drafts[OnboardingStep.CATEGORIES.value]
        budget = drafts[OnboardingStep.BUDGET.value]
        with ledger_owner_scope(owner_user_id):
            profile_ids, baseline_ids = await self._apply_profile_and_baseline(
                owner_user_id=owner_user_id,
                profile=profile,
                baseline=baseline,
                idempotency_key=idempotency_key,
            )
            account_by_draft = await self._apply_accounts(
                owner_user_id=owner_user_id,
                baseline=baseline,
                draft=accounts,
            )
            installment_ids = await self._apply_installments(
                owner_user_id=owner_user_id,
                draft=accounts,
                account_by_draft=account_by_draft,
                idempotency_key=idempotency_key,
            )
            category_by_draft = await self._apply_categories(
                owner_user_id=owner_user_id,
                draft=categories,
            )
            subscription_ids = await self._apply_subscriptions(
                owner_user_id=owner_user_id,
                draft=accounts,
                account_by_draft=account_by_draft,
            )
            budget_ids = await self._apply_budget(
                owner_user_id=owner_user_id,
                draft=budget,
                categories=categories,
                category_by_draft=category_by_draft,
            )
            memory_ids = await self._enqueue_memory_projection(
                owner_user_id=owner_user_id,
                profile=profile,
                idempotency_key=idempotency_key,
            )
        return {
            "financial_profiles": profile_ids,
            "financial_baselines": baseline_ids,
            "accounts": list(account_by_draft.values()),
            "installments": installment_ids,
            "subscriptions": subscription_ids,
            "categories": list(category_by_draft.values()),
            "budgets": budget_ids,
            "memory_outbox": memory_ids,
        }

    async def _apply_profile_and_baseline(
        self,
        *,
        owner_user_id: str,
        profile: dict[str, Any],
        baseline: dict[str, Any],
        idempotency_key: str,
    ) -> tuple[list[str], list[str]]:
        profile_key = f"{idempotency_key}:profile"
        baseline_key = f"{idempotency_key}:baseline"
        async with session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO user_financial_profiles (
                        owner_user_id, preferred_name, age_band,
                        employment_status, risk_posture, primary_financial_goal,
                        onboarding_idempotency_key
                    ) VALUES (
                        :owner, :preferred_name, :age_band, :employment_status,
                        :risk_posture, :goal, :key
                    )
                    ON CONFLICT (owner_user_id) DO UPDATE SET
                        preferred_name = EXCLUDED.preferred_name,
                        age_band = EXCLUDED.age_band,
                        employment_status = EXCLUDED.employment_status,
                        risk_posture = EXCLUDED.risk_posture,
                        primary_financial_goal = EXCLUDED.primary_financial_goal,
                        onboarding_idempotency_key =
                            EXCLUDED.onboarding_idempotency_key,
                        updated_at = NOW()
                    """
                ),
                {
                    "owner": owner_user_id,
                    "preferred_name": baseline["preferred_name"],
                    "age_band": profile["age_band"],
                    "employment_status": profile["employment_status"],
                    "risk_posture": profile["risk_posture"],
                    "goal": profile["primary_financial_goal"],
                    "key": profile_key,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO user_financial_baselines (
                        owner_user_id, reporting_currency,
                        average_monthly_take_home_income,
                        average_monthly_all_in_expenses, income_stability,
                        expense_tag_percentages, confirmed_at,
                        onboarding_idempotency_key
                    ) VALUES (
                        :owner, :currency, :income, :expenses, :stability,
                        CAST(:tag_percentages AS jsonb), :confirmed_at, :key
                    )
                    ON CONFLICT (owner_user_id) DO UPDATE SET
                        reporting_currency = EXCLUDED.reporting_currency,
                        average_monthly_take_home_income =
                            EXCLUDED.average_monthly_take_home_income,
                        average_monthly_all_in_expenses =
                            EXCLUDED.average_monthly_all_in_expenses,
                        income_stability = EXCLUDED.income_stability,
                        expense_tag_percentages = EXCLUDED.expense_tag_percentages,
                        confirmed_at = EXCLUDED.confirmed_at,
                        onboarding_idempotency_key =
                            EXCLUDED.onboarding_idempotency_key,
                        updated_at = NOW()
                    """
                ),
                {
                    "owner": owner_user_id,
                    "currency": baseline["reporting_currency"].upper(),
                    "income": baseline["average_monthly_take_home_income"],
                    "expenses": baseline["average_monthly_all_in_expenses"],
                    "stability": baseline["income_stability"],
                    "tag_percentages": json.dumps(
                        baseline["expense_tag_percentages"], sort_keys=True
                    ),
                    "confirmed_at": datetime.now(UTC),
                    "key": baseline_key,
                },
            )
        return [owner_user_id], [owner_user_id]

    async def _apply_accounts(
        self,
        *,
        owner_user_id: str,
        baseline: dict[str, Any],
        draft: dict[str, Any],
    ) -> dict[str, str]:
        ledger_repo = self._ledger_repository_factory(owner_user_id=owner_user_id)
        ledger_id = await ledger_repo.ensure_primary_ledger()
        await ledger_repo.update_ledger(
            str(ledger_id),
            reporting_currency=baseline["reporting_currency"].upper(),
        )
        repo = self._account_repository_factory(owner_user_id=owner_user_id)
        existing = {
            str(row["name"]).strip().casefold(): row
            for row in await repo.get_all_accounts()
        }
        result: dict[str, str] = {}
        for cash in draft["cash_accounts"]:
            key = cash["name"].strip().casefold()
            row = existing.get(key)
            account_payload = {
                "name": cash["name"],
                "account_type": "asset",
                "currency_code": cash["currency_code"],
                "opening_balance": cash["balance"],
                "include_net_worth": True,
                "notes": None,
                "card_network": "generic",
                "card_last4": None,
                "credit_card": None,
            }
            if row is None:
                row = await repo.create_account(
                    name=cash["name"],
                    account_type="asset",
                    currency_code=cash["currency_code"],
                    opening_balance=cash["balance"],
                    opening_balance_as_of=(
                        date.fromisoformat(str(cash["balance_as_of"]))
                        if cash.get("balance_as_of")
                        else None
                    ),
                )
                existing[key] = row
            else:
                LedgerOnboardingStageApplier._assert_account_matches(
                    row,
                    account_payload,
                    compare_balance=False,
                )
            result[cash["draft_id"]] = str(row["id"])

        remaining_by_card: dict[str, Decimal] = {}
        for installment in draft["installments"]:
            card_id = installment["credit_card_draft_id"]
            remaining_by_card[card_id] = remaining_by_card.get(
                card_id, Decimal("0")
            ) + Decimal(str(installment["remaining_amount"]))
        for card in draft["credit_cards"]:
            key = card["name"].strip().casefold()
            row = existing.get(key)
            funding_draft_id = card.get("default_funding_cash_account_draft_id")
            card_remaining = remaining_by_card.get(card["draft_id"], Decimal("0"))
            underlying = Decimal(str(card["bank_total_exposure"])) - card_remaining
            credit_card = {
                "credit_limit": card["credit_limit"],
                "statement_day": card["statement_day"],
                "payment_due_day": card["payment_due_day"],
                "repayment_behavior": card["repayment_behavior"],
                "apr": card.get("apr"),
                "planned_monthly_payment": card.get("planned_monthly_payment"),
                "default_funding_account_id": (
                    result.get(funding_draft_id) if funding_draft_id else None
                ),
            }
            account_payload = {
                "name": card["name"],
                "account_type": "credit_card",
                "currency_code": card["currency_code"],
                "opening_balance": -underlying,
                "include_net_worth": True,
                "notes": None,
                "card_network": card["card_network"],
                "card_last4": card["card_last4"],
                "credit_card": credit_card,
            }
            if row is None:
                row = await repo.create_account(
                    name=card["name"],
                    account_type="credit_card",
                    currency_code=card["currency_code"],
                    opening_balance=-underlying,
                    card_network=card["card_network"],
                    card_last4=card["card_last4"],
                    credit_card=credit_card,
                )
                existing[key] = row
            else:
                LedgerOnboardingStageApplier._assert_account_matches(
                    row,
                    account_payload,
                    compare_balance=False,
                )
            result[card["draft_id"]] = str(row["id"])
        return result

    async def _apply_subscriptions(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
        account_by_draft: dict[str, str],
    ) -> list[str]:
        subscriptions = list(draft.get("subscriptions") or [])
        if not subscriptions:
            return []
        repo = self._subscription_repository_factory(owner_user_id=owner_user_id)
        as_of = ledger_business_date()
        existing_rows = await repo.list(as_of=as_of, active_only=False)

        def schedule_identity(value: Any) -> str:
            schedule = value if isinstance(value, dict) else {}
            return json.dumps(
                {
                    key: schedule[key]
                    for key in (
                        "frequency",
                        "effective_from",
                        "timezone",
                        "weekday",
                        "day_mode",
                        "day_of_month",
                        "month_of_year",
                        "quarter_phase_month",
                    )
                    if schedule.get(key) is not None
                },
                sort_keys=True,
            )

        def identity(row: dict[str, Any]) -> tuple[Any, ...]:
            return (
                str(row.get("name") or "").strip().casefold(),
                str(row.get("account_id") or ""),
                str(row.get("amount") or ""),
                str(row.get("currency") or "").upper(),
                schedule_identity(row.get("schedule")),
            )

        existing_by_identity = {identity(row): row for row in existing_rows}
        ids: list[str] = []
        for subscription in subscriptions:
            account_id = account_by_draft[subscription["account_draft_id"]]
            payload = {
                "name": subscription["name"],
                "amount": Decimal(str(subscription["amount"])),
                "currency": subscription["currency"],
                "schedule": dict(subscription["schedule"]),
                "category_id": None,
                "account_id": account_id,
                "tags": [],
                "auto_post": bool(subscription.get("auto_post", False)),
                "as_of": as_of,
                "source_url": subscription.get("source_url"),
            }
            existing = existing_by_identity.get(
                identity(
                    {
                        **payload,
                        "amount": subscription["amount"],
                        "schedule": subscription["schedule"],
                    }
                )
            )
            if existing is None:
                existing = await repo.create(**payload)
                existing_by_identity[identity(existing)] = existing
            ids.append(str(existing["id"]))
        return ids

    async def _apply_installments(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
        account_by_draft: dict[str, str],
        idempotency_key: str,
    ) -> list[str]:
        repo = self._installment_repository_factory(owner_user_id=owner_user_id)
        ids: list[str] = []
        for row in draft["installments"]:
            currency = next(
                card["currency_code"]
                for card in draft["credit_cards"]
                if card["draft_id"] == row["credit_card_draft_id"]
            )
            command = InstallmentCommand.from_mapping(
                {
                    "name": row["name"],
                    "amount_basis": row["amount_basis"],
                    "amount": row["amount"],
                    "fee_basis": row["fee_basis"],
                    "fee_amount": row.get("fee_amount"),
                    "currency": currency,
                    "frequency": "monthly",
                    "installments_total": row["installments_total"],
                    "installments_paid": row["installments_paid"],
                    "start_date": row["start_date"],
                    "next_due_date": row["next_due_date"],
                    "account_id": account_by_draft[row["credit_card_draft_id"]],
                    "category_id": None,
                    "auto_post": True,
                    "exclude_from_budget": True,
                    "exclude_from_ei": False,
                    "idempotency_key": (
                        f"{idempotency_key}:installment:{row['draft_id']}"
                    ),
                    "origin": "onboarding",
                    "create_adjustment_transaction": False,
                }
            )
            created = await InstallmentLifecycle(repo).create(command)
            ids.append(str(created["id"]))
        return ids

    async def _apply_categories(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
    ) -> dict[str, str]:
        legacy = LedgerOnboardingStageApplier(
            category_repository_factory=self._category_repository_factory
        )
        ids = await legacy._apply_categories(
            owner_user_id=owner_user_id,
            draft=draft,
        )
        return {
            row["draft_id"]: entity_id
            for row, entity_id in zip(draft["categories"], ids, strict=True)
        }

    async def _apply_budget(
        self,
        *,
        owner_user_id: str,
        draft: dict[str, Any],
        categories: dict[str, Any],
        category_by_draft: dict[str, str],
    ) -> list[str]:
        repo = self._budget_repository_factory(owner_user_id=owner_user_id)
        await repo.save_plan(
            scope="from_month",
            month=draft["month"],
            total_amount=Decimal(str(draft["ordinary_expense_budget"])),
            currency=draft["currency"],
            allocations=[
                {
                    "category_id": category_by_draft[row["category_draft_id"]],
                    "amount": Decimal(str(row["amount"])),
                }
                for row in draft["category_allocations"]
            ],
            tag_allocations=[
                {**row, "amount": Decimal(str(row["amount"]))}
                for row in draft["tag_allocations"]
            ],
            allow_nested_category_allocations=(
                categories.get("hierarchy_mode", "multi") == "multi"
            ),
        )
        return [f"budget-plan:{draft['month']}:from_month"]

    async def _enqueue_memory_projection(
        self,
        *,
        owner_user_id: str,
        profile: dict[str, Any],
        idempotency_key: str,
    ) -> list[str]:
        outbox_key = f"{idempotency_key}:memory"
        outbox_id = uuid.uuid5(uuid.NAMESPACE_URL, outbox_key)
        payload = {
            "risk_posture": profile["risk_posture"],
            "primary_financial_goal": profile["primary_financial_goal"],
        }
        async with session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO onboarding_memory_outbox (
                        id, owner_user_id, idempotency_key, payload
                    ) VALUES (:id, :owner, :key, CAST(:payload AS jsonb))
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """
                ),
                {
                    "id": outbox_id,
                    "owner": owner_user_id,
                    "key": outbox_key,
                    "payload": json.dumps(payload, sort_keys=True),
                },
            )
        if self._curated_memory is not None:
            try:
                await self._curated_memory.write(
                    user_id=owner_user_id,
                    memory_type="user_profile",
                    title="Primary financial goal and risk posture",
                    body=json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    source="user_edit",
                    source_session_id=outbox_key,
                    confidence=1.0,
                )
                async with session_scope() as session:
                    await session.execute(
                        text(
                            """
                            UPDATE onboarding_memory_outbox
                            SET status = 'projected', projected_at = NOW()
                            WHERE owner_user_id = :owner AND idempotency_key = :key
                            """
                        ),
                        {"owner": owner_user_id, "key": outbox_key},
                    )
            except Exception:
                logger.exception(
                    "onboarding_memory_projection_failed",
                    extra={"owner_user_id": owner_user_id},
                )
        return [str(outbox_id)]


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
        curated = self._curated_memory
        memory = None
        created_memory = None
        goal_write_attempted = False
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
                create_request = GoalCreateRequest.model_validate(payload)
                goal_key = "onboarding-goal:" + str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"{idempotency_key}:{create_request.idempotency_key}",
                    )
                )
                goal_payload = create_request.model_dump(mode="python")
                goal_payload["idempotency_key"] = goal_key
                goal_write_attempted = True
                existing = await goal_repo.create(goal_payload)
                activated = await goal_repo.transition_lifecycle(
                    str(existing["id"]),
                    to_state="active",
                    reason="Onboarding Goal confirmed",
                    idempotency_key=f"{goal_key}:activate",
                    expected_state={
                        "definition_revision_id": str(existing["definition"]["id"]),
                        "lifecycle_state": "draft",
                        "funding_binding_revision": None,
                    },
                )
                if activated is None:
                    raise RuntimeError("Onboarding Goal disappeared during activation")
                goal_ids.append(str(activated["id"]))
        except Exception:
            # Goal commands are ledger-scoped and exactly-once. Once a write may
            # have reached the repository, retain its receipt and let the same
            # onboarding attempt resume; compensating would make receipt replay
            # return a historical row that can no longer be activated.
            if (
                not goal_write_attempted
                and curated is not None
                and created_memory is not None
            ):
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
                if account_payload.get("account_type") in {"liability", "credit_card"}:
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
        *,
        compare_balance: bool = True,
    ) -> None:
        expected_type = expected.get("account_type")
        opening_balance = float(expected.get("opening_balance") or 0)
        if expected_type in {"liability", "credit_card"}:
            opening_balance = -abs(opening_balance)
        comparisons: dict[str, Any] = {
            "type": expected.get("account_type"),
            "currency_code": str(expected.get("currency_code") or "").upper(),
            "include_net_worth": bool(expected.get("include_net_worth", True)),
            "notes": expected.get("notes"),
            "card_network": expected.get("card_network") or "generic",
            "card_last4": expected.get("card_last4"),
        }
        if compare_balance:
            comparisons["current_balance"] = opening_balance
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
                    entity_by_draft_id[parent_draft_id] if parent_draft_id else None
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
            total_amount=Decimal(str(draft["total_amount"])),
            currency=draft["currency"],
            allocations=[
                {**row, "amount": Decimal(str(row["amount"]))}
                for row in draft["allocations"]
            ],
            tag_allocations=[
                {**row, "amount": Decimal(str(row["amount"]))}
                for row in draft["tag_allocations"]
            ],
        )
        return [f"budget-plan:{draft['month']}:from_month"]
