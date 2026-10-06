"""Canonical product writes for a completed form-driven onboarding."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from vestry.ledger.db import session_scope
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.onboarding.drafts import OnboardingDraft


class LedgerOnboardingApplier:
    """Write onboarding data through the same repositories as the formal app."""

    def __init__(
        self,
        *,
        ledger_repository_factory: Callable[..., Any] = LedgerRepository,
        account_repository_factory: Callable[..., Any] = LedgerAccountRepository,
        category_repository_factory: Callable[..., Any] = LedgerCategoryRepository,
    ) -> None:
        self._ledger_repository_factory = ledger_repository_factory
        self._account_repository_factory = account_repository_factory
        self._category_repository_factory = category_repository_factory

    async def apply(
        self,
        *,
        owner_user_id: str,
        draft: OnboardingDraft,
        idempotency_key: str,
        csv_entity_ids_by_type: dict[str, list[str]] | None = None,
    ) -> dict[str, list[str]]:
        with ledger_owner_scope(owner_user_id):
            await self._apply_profile_and_baseline(
                owner_user_id=owner_user_id,
                draft=draft,
                idempotency_key=idempotency_key,
            )
            ledger_repo = self._ledger_repository_factory(owner_user_id=owner_user_id)
            ledger_id = await ledger_repo.ensure_primary_ledger()
            if (
                await ledger_repo.update_ledger(
                    str(ledger_id), reporting_currency=draft.reporting_currency
                )
                is None
            ):
                raise RuntimeError("primary ledger could not be updated")

            if draft.source == "csv":
                entity_ids = csv_entity_ids_by_type or {}
                account_ids = list(entity_ids.get("accounts", []))
                category_ids = list(entity_ids.get("categories", []))
            else:
                account_ids = await self._apply_accounts(owner_user_id, draft)
                category_ids = await self._apply_categories(owner_user_id, draft)

        return {
            "financial_profiles": [owner_user_id],
            "financial_baselines": [owner_user_id],
            "accounts": account_ids,
            "categories": category_ids,
        }

    async def _apply_profile_and_baseline(
        self,
        *,
        owner_user_id: str,
        draft: OnboardingDraft,
        idempotency_key: str,
    ) -> None:
        async with session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO user_financial_profiles (
                        owner_user_id, preferred_name, age_band,
                        employment_status, risk_posture, primary_financial_goal,
                        onboarding_idempotency_key
                    ) VALUES (
                        :owner, :preferred_name, :age_band,
                        :employment_status, NULL, NULL, :key
                    )
                    ON CONFLICT (owner_user_id) DO UPDATE SET
                        preferred_name = EXCLUDED.preferred_name,
                        age_band = EXCLUDED.age_band,
                        employment_status = EXCLUDED.employment_status,
                        onboarding_idempotency_key =
                            EXCLUDED.onboarding_idempotency_key,
                        updated_at = NOW()
                    """
                ),
                {
                    "owner": owner_user_id,
                    "preferred_name": draft.preferred_name,
                    "age_band": draft.age_band,
                    "employment_status": draft.employment_status,
                    "key": f"{idempotency_key}:profile",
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
                        :tag_percentages, :confirmed_at, :key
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
                ).bindparams(bindparam("tag_percentages", type_=JSONB)),
                {
                    "owner": owner_user_id,
                    "currency": draft.reporting_currency,
                    "income": draft.average_monthly_take_home_income,
                    "expenses": draft.average_monthly_all_in_expenses,
                    "stability": draft.income_stability,
                    "tag_percentages": {},
                    "confirmed_at": datetime.now(UTC),
                    "key": f"{idempotency_key}:baseline",
                },
            )

    async def _apply_accounts(
        self, owner_user_id: str, draft: OnboardingDraft
    ) -> list[str]:
        repo = self._account_repository_factory(owner_user_id=owner_user_id)
        existing = {
            str(row["name"]).strip().casefold(): row
            for row in await repo.get_account_identities(include_goal_virtual=False)
        }
        ids: list[str] = []
        for account in draft.accounts:
            payload = account.model_dump(mode="python")
            name_key = account.name.strip().casefold()
            row = existing.get(name_key)
            if row is None:
                if account.account_type in {"liability", "credit_card"}:
                    payload["opening_balance"] = -abs(account.opening_balance)
                row = await repo.create_account(**payload)
                existing[name_key] = row
            else:
                if str(row["type"]) != account.account_type:
                    raise ValueError(
                        f"Account {account.name!r} already has another type"
                    )
                if str(row["currency_code"]).upper() != account.currency_code:
                    raise ValueError(
                        f"Account {account.name!r} already has another currency"
                    )
            ids.append(str(row["id"]))
        return ids

    async def _apply_categories(
        self, owner_user_id: str, draft: OnboardingDraft
    ) -> list[str]:
        repo = self._category_repository_factory(owner_user_id=owner_user_id)
        existing = await repo.list_categories()
        by_identity = {
            (
                str(row["type"]),
                str(row["name"]).strip().casefold(),
                str(row.get("parent_id") or ""),
            ): row
            for row in existing
        }
        ids: list[str] = []
        for parent in draft.categories:
            parent_row = by_identity.get(
                (parent.category_type, parent.name.casefold(), "")
            )
            if parent_row is None:
                parent_row = await repo.create(
                    name=parent.name, category_type=parent.category_type
                )
                by_identity[(parent.category_type, parent.name.casefold(), "")] = (
                    parent_row
                )
            parent_id = str(parent_row["id"])
            ids.append(parent_id)
            for child in parent.children:
                identity = (child.category_type, child.name.casefold(), parent_id)
                child_row = by_identity.get(identity)
                if child_row is None:
                    child_row = await repo.create(
                        name=child.name,
                        category_type=child.category_type,
                        parent_id=parent_id,
                    )
                    by_identity[identity] = child_row
                ids.append(str(child_row["id"]))
        return ids


def build_initial_health_snapshot(draft: OnboardingDraft) -> dict[str, Any]:
    income = draft.average_monthly_take_home_income
    expenses = draft.average_monthly_all_in_expenses
    surplus = income - expenses
    savings_rate = (surplus / income * Decimal("100")) if income else None
    return {
        "metrics": {
            "monthly_surplus": {
                "value": float(surplus),
                "status": "positive" if surplus >= 0 else "negative",
                "source": "user_estimate",
            },
            "savings_rate": {
                "value": float(savings_rate) if savings_rate is not None else None,
                "status": "available" if savings_rate is not None else "unavailable",
                "source": "user_estimate",
            },
        },
        "source_legend": {"user_estimate": "Based on onboarding estimates"},
    }
