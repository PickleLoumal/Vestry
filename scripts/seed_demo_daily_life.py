"""Seed realistic day-level spending for the isolated demo account.

The shape is calibrated to a Hong Kong young professional:
- mostly small daily food and transport transactions,
- weekly groceries and Octopus top-ups,
- monthly utilities/subscriptions,
- occasional healthcare, social, clothing, and travel-related spikes.

The October snapshot records actual-shaped fixture transactions only through
2026-10-06. Recurring schedules retain future obligations. Prices and assumptions
are documented in ``docs/demo-daily-life.md``; this is synthetic financial data.

Default mode is additive and idempotent. ``--reset-demo`` deletes and rebuilds
only the ledgers owned by the local ``demo`` user.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from vestry.application.services.installment_policy import (
    normalize_installment_terms,
    scheduled_due_date,
)
from vestry.application.services.recurring_journal import (
    build_subscription_charge_payload,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.application.services.users import UserService
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.db import (
    initialize_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardProfileModel,
    CurrentTransactionModel,
    FxRateModel,
    LedgerModel,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
)
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.subscription_recurrence import (
    advance_occurrence,
    project_occurrences,
)
from vestry.ledger.subscription_schedule_store import load_subscription_schedule_state
from vestry.presentation.schemas.goals import GoalCreateRequest

if TYPE_CHECKING:
    from vestry.market.engine import MarketDataEngine

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "Demo123456!"
DEMO_LEDGER_NAME = "Demo Ledger"
START_DATE = date(2025, 11, 1)
END_DATE = date(2026, 10, 6)
SEED = 20260504
REF_PREFIX = "demo-daily"


@dataclass(frozen=True)
class AccountSpec:
    name: str
    type: str
    currency: str
    opening_balance: Decimal
    display_order: int
    card_network: str = "generic"
    credit_card: dict[str, object] | None = None


@dataclass(frozen=True)
class CategorySpec:
    name: str
    type: str
    icon_key: str


@dataclass(frozen=True)
class SubscriptionSpec:
    name: str
    amount: Decimal
    currency: str
    frequency: str
    billing_anchor_date: date
    category: str
    account: str
    tags: tuple[str, ...]
    source_url: str | None = None
    icon_source: str | None = None
    auto_post: bool = True


ACCOUNT_SPECS = (
    AccountSpec("HSBC One", "asset", "HKD", Decimal("88000.00"), 0),
    AccountSpec("Cash Wallet", "asset", "HKD", Decimal("3200.00"), 1),
    AccountSpec("Octopus", "asset", "HKD", Decimal("450.00"), 2),
    AccountSpec("WeChat Pay", "asset", "CNY", Decimal("1800.00"), 3),
    AccountSpec("Suica", "asset", "JPY", Decimal("12000.00"), 4),
    AccountSpec("Emergency Savings", "asset", "HKD", Decimal("62000.00"), 5),
    AccountSpec("Investment Account", "asset", "HKD", Decimal("138000.00"), 6),
    AccountSpec(
        "Amex Platinum",
        "credit_card",
        "HKD",
        Decimal("-6200.00"),
        7,
        "amex",
        {
            "issuer": "American Express",
            "credit_limit": Decimal("80000.00"),
            "statement_day": 20,
            "payment_due_day": 10,
        },
    ),
    AccountSpec("Education Loan", "liability", "HKD", Decimal("-42000.00"), 8),
    AccountSpec("Travel Savings", "asset", "HKD", Decimal("0.00"), 9),
    AccountSpec("Tax Reserve", "asset", "HKD", Decimal("0.00"), 10),
)

CATEGORY_SPECS = (
    CategorySpec("Salary", "income", "Banknote"),
    CategorySpec("Side Project", "income", "Archive"),
    CategorySpec("Rent", "expense", "Home"),
    CategorySpec("Utilities", "expense", "Home"),
    CategorySpec("Internet & Mobile", "expense", "Smartphone"),
    CategorySpec("Dining", "expense", "ForkKnife"),
    CategorySpec("Coffee", "expense", "ForkKnife"),
    CategorySpec("Groceries", "expense", "ShoppingBag"),
    CategorySpec("Transport", "expense", "TrainFront"),
    CategorySpec("Software", "expense", "Smartphone"),
    CategorySpec("Fitness", "expense", "Heart"),
    CategorySpec("Healthcare", "expense", "Heart"),
    CategorySpec("Entertainment", "expense", "Plane"),
    CategorySpec("Personal Care", "expense", "ShoppingBag"),
    CategorySpec("Shopping", "expense", "ShoppingBag"),
    CategorySpec("Gifts", "expense", "Gift"),
    CategorySpec("Travel", "expense", "Plane"),
    CategorySpec("Loan Payment", "expense", "CreditCard"),
)

SUBSCRIPTION_SPECS = (
    SubscriptionSpec(
        "ChatGPT",
        Decimal("156.00"),
        "HKD",
        "monthly",
        date(2026, 5, 8),
        "Software",
        "Amex Platinum",
        ("demo-daily", "builder_productivity", "ai_subscription"),
        icon_source="monogram",
    ),
    SubscriptionSpec(
        "GitHub Copilot Pro",
        Decimal("78.00"),
        "HKD",
        "monthly",
        date(2026, 5, 12),
        "Software",
        "Amex Platinum",
        ("demo-daily", "builder_productivity", "devtools"),
        source_url="https://github.com/features/copilot/plans",
    ),
    SubscriptionSpec(
        "Spotify Premium Individual",
        Decimal("78.00"),
        "HKD",
        "monthly",
        date(2026, 5, 15),
        "Entertainment",
        "Amex Platinum",
        ("demo-daily", "lifestyle_recovery", "music"),
        source_url="https://www.spotify.com/hk-en/premium/",
    ),
    SubscriptionSpec(
        "Adobe Photography Plan",
        Decimal("148.00"),
        "HKD",
        "monthly",
        date(2026, 5, 18),
        "Software",
        "Amex Platinum",
        ("demo-daily", "builder_productivity", "creative_tools"),
        source_url="https://www.adobe.com/hk_zh/creativecloud/plans.html",
    ),
    SubscriptionSpec(
        "Notion Plus",
        Decimal("78.00"),
        "HKD",
        "monthly",
        date(2026, 5, 21),
        "Software",
        "Amex Platinum",
        ("demo-daily", "builder_productivity", "knowledge_work"),
        source_url="https://www.notion.com/pricing",
    ),
    SubscriptionSpec(
        "YouTube Premium",
        Decimal("88.00"),
        "HKD",
        "monthly",
        date(2026, 5, 22),
        "Entertainment",
        "Amex Platinum",
        ("demo-daily", "lifestyle_recovery", "video"),
        source_url="https://support.google.com/youtube/answer/16475192",
    ),
    SubscriptionSpec(
        "Netflix Standard",
        Decimal("78.00"),
        "HKD",
        "monthly",
        date(2026, 5, 24),
        "Entertainment",
        "Amex Platinum",
        ("demo-daily", "lifestyle_recovery", "streaming"),
        source_url="https://www.netflix.com/hk-en/",
    ),
    SubscriptionSpec(
        "iCloud+ 2TB",
        Decimal("78.00"),
        "HKD",
        "monthly",
        date(2026, 5, 28),
        "Software",
        "Amex Platinum",
        ("demo-daily", "builder_productivity", "storage"),
        source_url="https://support.apple.com/en-hk/108047",
    ),
    SubscriptionSpec(
        "Figma Professional",
        Decimal("117.00"),
        "HKD",
        "monthly",
        date(2026, 6, 4),
        "Software",
        "Amex Platinum",
        ("demo-daily", "builder_productivity", "design"),
        source_url="https://www.figma.com/pricing/",
    ),
    SubscriptionSpec(
        "Gym membership",
        Decimal("680.00"),
        "HKD",
        "monthly",
        date(2026, 8, 10),
        "Fitness",
        "Amex Platinum",
        ("demo-daily", "Fixed Expenses", "fitness"),
    ),
    SubscriptionSpec(
        "Mobile and home broadband",
        Decimal("318.00"),
        "HKD",
        "monthly",
        date(2026, 8, 7),
        "Internet & Mobile",
        "HSBC One",
        ("demo-daily", "Fixed Expenses", "connectivity"),
    ),
    SubscriptionSpec(
        "Personal portfolio domain",
        Decimal("156.00"),
        "HKD",
        "yearly",
        date(2026, 8, 2),
        "Software",
        "Amex Platinum",
        ("demo-daily", "Fixed Expenses", "side-project"),
    ),
)


@dataclass(frozen=True)
class InstallmentSpec:
    slug: str
    name: str
    principal: Decimal
    periods: int
    start_date: date
    fee_total: Decimal = Decimal("0.00")


# All three contracts are illustrative, not advertised merchant/bank offers.
INSTALLMENT_SPECS = (
    InstallmentSpec(
        "desk-chair", "Ergonomic desk chair", Decimal("2400.00"), 3, date(2026, 7, 22)
    ),
    InstallmentSpec(
        "laptop", "Development laptop", Decimal("9000.00"), 12, date(2026, 8, 15)
    ),
    InstallmentSpec(
        "camera",
        "Side-project camera equipment",
        Decimal("7200.00"),
        6,
        date(2026, 9, 18),
        Decimal("216.00"),
    ),
)


def build_goal_definitions() -> tuple[dict[str, object], ...]:
    """Canonical funded and factor-backed goals; targets are scenario choices."""
    goals = []
    for slug, title, purpose, priority, amount, account in (
        (
            "emergency",
            "Emergency reserve",
            "Keep HK$120,000 liquid for unexpected bills.",
            "high",
            "120000.00",
            "Emergency Savings",
        ),
        (
            "travel",
            "Japan trip fund",
            "Save HK$18,000 for a future Japan trip.",
            "medium",
            "18000.00",
            "Travel Savings",
        ),
        (
            "tax",
            "Tax payment reserve",
            "Set aside HK$24,000; this is not a tax assessment.",
            "high",
            "24000.00",
            "Tax Reserve",
        ),
    ):
        goals.append(
            {
                "slug": slug,
                "account": account,
                "definition": {
                    "title": title,
                    "purpose": purpose,
                    "priority": priority,
                    "effective_from": date(2026, 8, 1),
                    "factors": [],
                    "funding_plan": {"currency": "HKD", "target_amount": amount},
                },
            }
        )
    goals.append(
        {
            "slug": "savings-rate",
            "account": None,
            "definition": {
                "title": "Sustainable monthly savings",
                "priority": "medium",
                "purpose": (
                    "Keep the three-month savings rate at least 20%, "
                    "and net cash flow positive."
                ),
                "effective_from": date(2026, 8, 1),
                "factors": [
                    {
                        "metric_key": "savings_rate_percent",
                        "window": {"kind": "trailing_months", "months": 3},
                        "presentation_role": "primary",
                        "direction": "at_least",
                        "healthy_boundary": "20",
                        "critical_boundary": "5",
                    },
                    {
                        "metric_key": "monthly_net_cash_flow",
                        "window": {"kind": "trailing_months", "months": 3},
                        "presentation_role": "supporting",
                        "direction": "at_least",
                        "healthy_boundary": "5000",
                        "critical_boundary": "0",
                    },
                ],
            },
        }
    )
    return tuple(goals)


SUBSCRIPTION_PAYMENT_ROWS: tuple[dict[str, object], ...] = (
    {
        "ref": f"{REF_PREFIX}:subscription:20260508:chatgpt",
        "account": "Amex Platinum",
        "amount": 156,
        "type": "expense",
        "date": date(2026, 5, 8),
        "category": "Software",
        "description": "ChatGPT",
        "subscription": "ChatGPT",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260608:chatgpt",
        "account": "Amex Platinum",
        "amount": 156,
        "type": "expense",
        "date": date(2026, 6, 8),
        "category": "Software",
        "description": "ChatGPT",
        "subscription": "ChatGPT",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260512:github-copilot",
        "account": "Amex Platinum",
        "amount": 78,
        "type": "expense",
        "date": date(2026, 5, 12),
        "category": "Software",
        "description": "GitHub Copilot Pro",
        "subscription": "GitHub Copilot Pro",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260515:spotify",
        "account": "Amex Platinum",
        "amount": 78,
        "type": "expense",
        "date": date(2026, 5, 15),
        "category": "Entertainment",
        "description": "Spotify Premium Individual",
        "subscription": "Spotify Premium Individual",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260518:adobe",
        "account": "Amex Platinum",
        "amount": 148,
        "type": "expense",
        "date": date(2026, 5, 18),
        "category": "Software",
        "description": "Adobe Photography Plan",
        "subscription": "Adobe Photography Plan",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260521:notion",
        "account": "Amex Platinum",
        "amount": 78,
        "type": "expense",
        "date": date(2026, 5, 21),
        "category": "Software",
        "description": "Notion Plus",
        "subscription": "Notion Plus",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260522:youtube",
        "account": "Amex Platinum",
        "amount": 88,
        "type": "expense",
        "date": date(2026, 5, 22),
        "category": "Entertainment",
        "description": "YouTube Premium",
        "subscription": "YouTube Premium",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260524:netflix",
        "account": "Amex Platinum",
        "amount": 78,
        "type": "expense",
        "date": date(2026, 5, 24),
        "category": "Entertainment",
        "description": "Netflix Standard",
        "subscription": "Netflix Standard",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260528:icloud",
        "account": "Amex Platinum",
        "amount": 78,
        "type": "expense",
        "date": date(2026, 5, 28),
        "category": "Software",
        "description": "iCloud+ 2TB",
        "subscription": "iCloud+ 2TB",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:subscription:20260604:figma",
        "account": "Amex Platinum",
        "amount": 117,
        "type": "expense",
        "date": date(2026, 6, 4),
        "category": "Software",
        "description": "Figma Professional",
        "subscription": "Figma Professional",
        "tags": ["subscription", "auto_post", "demo-daily"],
    },
)

MERCHANTS = {
    "Coffee": ["NOC coffee", "Fuel Espresso", "Arabica", "Office lobby coffee"],
    "Dining": [
        "Pret lunch",
        "Cha chaan teng lunch",
        "Sushi takeaway",
        "Thai dinner",
        "Central salad bowl",
        "Wonton noodles",
        "Team dinner",
        "Dim sum brunch",
    ],
    "Groceries": ["Marks & Spencer", "Market Place", "Don Don Donki", "M&S Food"],
    "Transport": ["MTR ride", "Minibus", "Taxi after dinner", "Airport Express"],
    "Entertainment": [
        "Movie with Michelle",
        "Drinks with Chloe",
        "Cocktails with Jason and Alex",
        "Exhibition with Natalie",
    ],
    "Shopping": ["Muji household items", "Uniqlo basics", "Bookstore purchase"],
    "Personal Care": ["Haircut", "Skincare refill", "Laundry"],
    "Healthcare": ["Clinic visit", "Pharmacy", "Dental cleaning"],
    "Travel": ["Shenzhen day trip", "Weekend ferry", "Japan trip deposit"],
}

SOCIAL_DINING_DESCRIPTIONS = (
    "Dinner with Jason",
    "Lunch with Michelle",
    "Dim sum with Alex and Natalie",
    "Sushi with Chloe",
    "Dinner with Marcus after work",
)

MONTHS = tuple(
    (year, month)
    for year, start_month, end_month in ((2025, 11, 12), (2026, 1, 5))
    for month in range(start_month, end_month + 1)
)

RECENT_TOP_UP_ROWS: tuple[dict[str, object], ...] = (
    {
        "ref": f"{REF_PREFIX}:recent:20260609:coffee",
        "account": "Amex Platinum",
        "amount": 42,
        "type": "expense",
        "date": date(2026, 6, 9),
        "category": "Coffee",
        "description": "Office lobby coffee",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260609:lunch",
        "account": "Amex Platinum",
        "amount": 108,
        "type": "expense",
        "date": date(2026, 6, 9),
        "category": "Dining",
        "description": "Cantonese lunch",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260609:mtr",
        "account": "Octopus",
        "amount": 32,
        "type": "expense",
        "date": date(2026, 6, 9),
        "category": "Transport",
        "description": "MTR commute",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260609:groceries",
        "account": "HSBC One",
        "amount": 286,
        "type": "expense",
        "date": date(2026, 6, 9),
        "category": "Groceries",
        "description": "Marks & Spencer grocery run",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260609:dinner",
        "account": "Amex Platinum",
        "amount": 168,
        "type": "expense",
        "date": date(2026, 6, 9),
        "category": "Dining",
        "description": "Simple dinner",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260610:coffee",
        "account": "Amex Platinum",
        "amount": 39,
        "type": "expense",
        "date": date(2026, 6, 10),
        "category": "Coffee",
        "description": "Office lobby coffee",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260610:lunch",
        "account": "Amex Platinum",
        "amount": 96,
        "type": "expense",
        "date": date(2026, 6, 10),
        "category": "Dining",
        "description": "Wonton noodles",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260610:mtr",
        "account": "Octopus",
        "amount": 28,
        "type": "expense",
        "date": date(2026, 6, 10),
        "category": "Transport",
        "description": "MTR commute",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260610:groceries",
        "account": "HSBC One",
        "amount": 318,
        "type": "expense",
        "date": date(2026, 6, 10),
        "category": "Groceries",
        "description": "Marks & Spencer",
        "tags": ["daily", "demo-daily"],
    },
    {
        "ref": f"{REF_PREFIX}:recent:20260610:movie",
        "account": "Amex Platinum",
        "amount": 218,
        "type": "expense",
        "date": date(2026, 6, 10),
        "category": "Entertainment",
        "description": "Movie night",
        "tags": ["exceptional", "demo-daily"],
    },
)


def build_subscription_payment_rows(
    end_date: date = END_DATE,
) -> list[dict[str, object]]:
    """Return charges due by the snapshot, using canonical anchored recurrence."""
    rows = [dict(row) for row in SUBSCRIPTION_PAYMENT_ROWS if row["date"] <= end_date]
    covered = {
        (str(row["subscription"]), row["date"])
        for row in rows
        if row.get("subscription") and isinstance(row.get("date"), date)
    }

    for spec in SUBSCRIPTION_SPECS:
        charge_date = spec.billing_anchor_date
        while charge_date <= end_date:
            key = (spec.name, charge_date)
            if key not in covered:
                day_key = charge_date.strftime("%Y%m%d")
                slug = "-".join(spec.name.casefold().replace("+", " plus ").split())
                rows.append(
                    {
                        "ref": f"{REF_PREFIX}:subscription:{day_key}:{slug}",
                        "account": spec.account,
                        "amount": spec.amount,
                        "currency": spec.currency,
                        "type": "expense",
                        "date": charge_date,
                        "category": spec.category,
                        "description": spec.name,
                        "subscription": spec.name,
                        "tags": [*spec.tags, "Fixed Expenses"],
                    }
                )
                covered.add(key)

            charge_date = advance_occurrence(
                spec.frequency, charge_date, anchor_date=spec.billing_anchor_date
            )

    return rows


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2))).quantize(Decimal("0.01"))


def daterange(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


async def ensure_user() -> str:
    memory = RuntimeStore()
    service = UserService(memory)
    user = await service.get_by_username(DEMO_USERNAME)
    if user is None:
        user = await service.create_user(
            username=DEMO_USERNAME,
            password=DEMO_PASSWORD,
            is_admin=True,
        )
    return str(user.id)


async def ensure_ledger(session, user_id: str) -> LedgerModel:
    ledger = await session.scalar(
        select(LedgerModel)
        .where(
            LedgerModel.owner_user_id == user_id, LedgerModel.name == DEMO_LEDGER_NAME
        )
        .order_by(LedgerModel.created_at.asc())
        .limit(1)
    )
    if ledger is not None:
        return ledger
    ledger = LedgerModel(
        name=DEMO_LEDGER_NAME,
        reporting_currency="HKD",
        owner_user_id=user_id,
    )
    session.add(ledger)
    await session.flush()
    return ledger


async def reset_demo_ledgers(session, user_id: str) -> int:
    ledgers = (
        (
            await session.execute(
                select(LedgerModel).where(LedgerModel.owner_user_id == user_id)
            )
        )
        .scalars()
        .all()
    )
    for ledger in ledgers:
        await session.delete(ledger)
    await session.flush()
    return len(ledgers)


async def ensure_fx_rates(session, ledger_id: UUID) -> None:
    as_of = datetime.combine(START_DATE, datetime.min.time(), tzinfo=UTC)
    for base_currency, quote_currency, rate in (
        ("CNY", "HKD", Decimal("1.0800000000")),
        ("JPY", "HKD", Decimal("0.0510000000")),
    ):
        existing = await session.scalar(
            select(FxRateModel).where(
                FxRateModel.ledger_id == ledger_id,
                FxRateModel.base_currency == base_currency,
                FxRateModel.quote_currency == quote_currency,
                FxRateModel.as_of == as_of,
            )
        )
        if existing is not None:
            existing.rate = rate
            existing.source = "demo_seed"
            continue
        session.add(
            FxRateModel(
                ledger_id=ledger_id,
                base_currency=base_currency,
                quote_currency=quote_currency,
                rate=rate,
                as_of=as_of,
                source="demo_seed",
            )
        )
    await session.flush()


async def ensure_accounts(session, ledger_id: UUID) -> dict[str, UUID]:
    existing = {
        row.name: row
        for row in (
            await session.execute(
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.ledger_id == ledger_id)
            )
        ).scalars()
    }
    out: dict[str, UUID] = {}
    for spec in ACCOUNT_SPECS:
        account = existing.get(spec.name)
        has_credit_card_profile = False
        if account is None:
            account = AccountModel(
                ledger_id=ledger_id,
                name=spec.name,
                type=spec.type,
                currency=spec.currency,
                opening_balance=spec.opening_balance,
                opening_balance_as_of=(
                    START_DATE if spec.opening_balance != Decimal("0") else None
                ),
                include_in_net_worth=True,
                display_order=spec.display_order,
                card_network=spec.card_network,
            )
            session.add(account)
            await session.flush()
        else:
            has_credit_card_profile = account.credit_card_profile is not None
        if spec.credit_card and not has_credit_card_profile:
            session.add(
                CreditCardProfileModel(account_id=account.id, **spec.credit_card)
            )
            await session.flush()
        out[spec.name] = account.id
    return out


async def ensure_categories(session, ledger_id: UUID) -> dict[tuple[str, str], UUID]:
    existing = {
        (row.name, row.type): row
        for row in (
            await session.execute(
                select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
            )
        ).scalars()
    }
    out: dict[tuple[str, str], UUID] = {}
    for spec in CATEGORY_SPECS:
        category = existing.get((spec.name, spec.type))
        if category is None:
            category = CategoryModel(
                ledger_id=ledger_id,
                name=spec.name,
                type=spec.type,
                is_budgetable=spec.type == "expense",
                icon_key=spec.icon_key,
            )
            session.add(category)
            await session.flush()
        elif category.icon_key != spec.icon_key:
            category.icon_key = spec.icon_key
        out[(spec.name, spec.type)] = category.id
    return out


async def ensure_subscriptions(
    session,
    ledger_id: UUID,
    accounts: dict[str, UUID],
    categories: dict[tuple[str, str], UUID],
    *,
    market_data_provider: MarketDataEngine,
    owner_user_id: str,
    end_date: date = END_DATE,
) -> dict[str, UUID]:
    existing = {
        row.name.casefold(): row
        for row in (
            await session.execute(
                select(SubscriptionModel).where(
                    SubscriptionModel.ledger_id == ledger_id
                )
            )
        ).scalars()
    }
    out: dict[str, UUID] = {}
    repository = LedgerSubscriptionRepository(
        str(ledger_id),
        owner_user_id=owner_user_id,
        market_data_provider=market_data_provider,
    )
    for spec in SUBSCRIPTION_SPECS:
        if spec.billing_anchor_date > end_date:
            continue
        row = existing.get(spec.name.casefold())
        if row is None:
            result = await repository.create(
                name=spec.name,
                source_url=spec.source_url,
                icon_source=spec.icon_source,
                amount=spec.amount,
                currency=spec.currency,
                schedule={
                    "frequency": spec.frequency,
                    "subscription_date": spec.billing_anchor_date,
                    "timezone": "Asia/Hong_Kong",
                },
                category_id=str(categories[(spec.category, "expense")]),
                account_id=str(accounts[spec.account]),
                as_of=end_date,
                tags=business_tags([*spec.tags, "fixed"]),
                auto_post=spec.auto_post,
            )
            row = await session.get(SubscriptionModel, UUID(result["id"]))
        out[spec.name] = row.id
    return out


def business_tags(tags: list[str]) -> list[str]:
    """Apply the completed business-tag migration at the legacy fixture boundary."""
    names = {
        "fixed": "Fixed Expenses",
        "daily": "Daily Expenses",
        "exceptional": "Unexpected Expenses",
    }
    structural = {
        "subscription",
        "auto_post",
        "installment",
        "settle",
        "credit-card-payment",
    }
    return list(
        dict.fromkeys(names.get(tag, tag) for tag in tags if tag not in structural)
    )


async def ensure_installments(
    *,
    ledger_id: UUID,
    owner_user_id: str,
    accounts: dict[str, UUID],
    categories: dict[tuple[str, str], UUID],
    market_data_provider: MarketDataEngine,
    end_date: date,
) -> None:
    repository = LedgerInstallmentRepository(
        str(ledger_id),
        owner_user_id=owner_user_id,
        market_data_provider=market_data_provider,
    )
    for spec in INSTALLMENT_SPECS:
        if spec.start_date > end_date:
            continue
        fee_basis = "total" if spec.fee_total else "none"
        contract = normalize_installment_terms(
            amount_basis="principal_total",
            amount=spec.principal,
            installments_total=spec.periods,
            currency="HKD",
            fee_basis=fee_basis,
            fee_amount=spec.fee_total if spec.fee_total else None,
        )
        result = await repository.create(
            name=spec.name,
            contract=contract,
            amount_basis="principal_total",
            input_amount=spec.principal,
            fee_basis=fee_basis,
            fee_amount=spec.fee_total if spec.fee_total else None,
            currency="HKD",
            installments_total=spec.periods,
            start_date=spec.start_date,
            next_due_date=spec.start_date,
            account_id=str(accounts["Amex Platinum"]),
            category_id=str(categories[("Shopping", "expense")]),
            tags=[REF_PREFIX, "Fixed Expenses", "equipment"],
            auto_post=True,
            notes="Synthetic demo contract; not an advertised bank or merchant offer.",
            idempotency_key=f"{REF_PREFIX}:installment:{spec.slug}",
        )
        for number in range(result["installments_paid"] + 1, spec.periods + 1):
            due = scheduled_due_date(
                anchor_date=spec.start_date,
                frequency="monthly",
                payment_number=number,
            )
            if due > end_date:
                break
            paid = await repository.pay(
                result["id"],
                expected_payment_number=number,
                payment_date=due,
                idempotency_key=f"{REF_PREFIX}:installment:{spec.slug}:{number}",
            )
            if paid is None:
                raise RuntimeError(f"Could not post {spec.slug} installment {number}")


async def ensure_goals(
    *,
    ledger_id: UUID,
    owner_user_id: str,
    accounts: dict[str, UUID],
    market_data_provider: MarketDataEngine,
    end_date: date,
) -> None:
    repository = LedgerGoalRepository(
        str(ledger_id),
        owner_user_id=owner_user_id,
        market_data_provider=market_data_provider,
    )
    for spec in build_goal_definitions():
        if spec["definition"]["effective_from"] > end_date:
            continue
        payload = GoalCreateRequest.model_validate(
            {
                "idempotency_key": f"{REF_PREFIX}:goal:{spec['slug']}",
                "definition": spec["definition"],
            }
        ).model_dump(mode="json")
        goal = await repository.create(payload)
        if spec["account"] is not None:
            await repository.bind_funding(
                goal["id"],
                {
                    "funding_mode": "existing",
                    "existing_account_id": str(accounts[spec["account"]]),
                    "include_account_balance": True,
                    "expected_state": {
                        "definition_revision_id": goal["definition"]["id"],
                        "lifecycle_state": goal["lifecycle_state"],
                        "funding_binding_revision": None,
                    },
                    "idempotency_key": f"{REF_PREFIX}:goal-bind:{spec['slug']}",
                },
            )


def add_row(rows: list[dict[str, object]], **row: object) -> None:
    rows.append(row)


def build_extension_rows(end_date: date) -> list[dict[str, object]]:
    """Add dated events and savings transfers without perturbing the old RNG."""
    rows = []
    for current in daterange(date(2026, 8, 1), end_date):
        if current.day == 26:
            for slug, destination, amount in (
                ("travel-fund", "Travel Savings", 1500),
                ("tax-reserve", "Tax Reserve", 2000),
            ):
                add_row(
                    rows,
                    ref=f"{REF_PREFIX}:{current:%Y%m}:{slug}",
                    account="HSBC One",
                    counter_account=destination,
                    amount=amount,
                    type="transfer",
                    date=current,
                    category=None,
                    description=f"Monthly transfer to {destination}",
                    tags=[REF_PREFIX, "savings", slug],
                )
    for day, slug, account, amount, currency, kind, category, description in (
        (
            date(2026, 7, 29),
            "dental",
            "Amex Platinum",
            780,
            "HKD",
            "expense",
            "Healthcare",
            "Dental check-up and cleaning",
        ),
        (
            date(2026, 8, 6),
            "umbrella",
            "Amex Platinum",
            129,
            "HKD",
            "expense",
            "Shopping",
            "Rainy-season umbrella replacement",
        ),
        (
            date(2026, 8, 12),
            "cloud-usage",
            "Amex Platinum",
            94,
            "HKD",
            "expense",
            "Software",
            "Side-project cloud usage",
        ),
        (
            date(2026, 8, 19),
            "freelance",
            "HSBC One",
            14000,
            "HKD",
            "income",
            "Side Project",
            "Freelance website delivery payment",
        ),
        (
            date(2026, 8, 22),
            "shenzhen",
            "WeChat Pay",
            216,
            "CNY",
            "expense",
            "Dining",
            "Shenzhen weekend dinner",
        ),
        (
            date(2026, 9, 3),
            "flight",
            "Amex Platinum",
            2280,
            "HKD",
            "expense",
            "Travel",
            "Tokyo weekend return flight",
        ),
        (
            date(2026, 9, 5),
            "tokyo-transit",
            "Suica",
            1460,
            "JPY",
            "expense",
            "Transport",
            "Tokyo metro and JR rides",
        ),
        (
            date(2026, 9, 5),
            "tokyo-hotel",
            "Amex Platinum",
            9800,
            "JPY",
            "expense",
            "Travel",
            "Tokyo weekend hotel, card settled in HKD",
        ),
        (
            date(2026, 9, 9),
            "freelance",
            "HSBC One",
            10500,
            "HKD",
            "income",
            "Side Project",
            "Freelance design milestone payment",
        ),
        (
            date(2026, 9, 16),
            "mooncakes",
            "Amex Platinum",
            398,
            "HKD",
            "expense",
            "Gifts",
            "Mid-Autumn mooncake gifts",
        ),
        (
            date(2026, 9, 25),
            "family-dinner",
            "Amex Platinum",
            880,
            "HKD",
            "expense",
            "Dining",
            "Mid-Autumn family dinner",
        ),
        (
            date(2026, 9, 26),
            "shenzhen",
            "WeChat Pay",
            128,
            "CNY",
            "expense",
            "Dining",
            "Holiday Shenzhen lunch",
        ),
        (
            date(2026, 10, 1),
            "museum",
            "Amex Platinum",
            70,
            "HKD",
            "expense",
            "Entertainment",
            "National Day museum outing",
        ),
        (
            date(2026, 10, 2),
            "friends-lunch",
            "Amex Platinum",
            248,
            "HKD",
            "expense",
            "Dining",
            "Lunch with friends",
        ),
        (
            date(2026, 10, 5),
            "doctor",
            "Amex Platinum",
            420,
            "HKD",
            "expense",
            "Healthcare",
            "Clinic consultation",
        ),
    ):
        if day <= end_date:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:event:{day:%Y%m%d}:{slug}",
                account=account,
                amount=amount,
                currency=currency,
                type=kind,
                date=day,
                category=category,
                description=description,
                tags=[
                    REF_PREFIX,
                    "income" if kind == "income" else "Unexpected Expenses",
                    slug,
                ],
            )
    return rows


def build_rows(end_date: date = END_DATE) -> list[dict[str, object]]:
    rng = random.Random(SEED)
    rows: list[dict[str, object]] = []

    for current in daterange(START_DATE, end_date):
        weekday = current.weekday()
        is_weekend = weekday >= 5
        month_key = current.strftime("%Y%m")
        day_key = current.strftime("%Y%m%d")

        if current.day == 1:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:rent",
                account="HSBC One",
                amount=14500,
                type="expense",
                date=current,
                category="Rent",
                description="Monthly rent",
                tags=["fixed", "demo-daily"],
            )
        if current.day == 3:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:utilities",
                account="HSBC One",
                amount=rng.choice(
                    [830, 980, 1180, 1320]
                    if current >= date(2026, 8, 1) and current.month in (8, 9)
                    else [520, 610, 740, 830]
                ),
                type="expense",
                date=current,
                category="Utilities",
                description="Electricity and water bill",
                tags=["fixed", "demo-daily"],
            )
        if current.day == 7 and current < date(2026, 8, 1):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:mobile",
                account="HSBC One",
                amount=318,
                type="expense",
                date=current,
                category="Internet & Mobile",
                description="Mobile and home broadband",
                tags=["fixed", "demo-daily"],
            )
        if current.day in (9, 17):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:software",
                account="Amex Platinum",
                amount=rng.choice([78, 118, 158, 198]),
                type="expense",
                date=current,
                category="Software",
                description=rng.choice(
                    [
                        "Developer template",
                        "Design assets",
                        "Cloud usage",
                        "Stock photos",
                    ]
                    if current >= date(2026, 8, 1)
                    else ["iCloud storage", "Notion", "ChatGPT", "Spotify"]
                ),
                tags=["fixed", "demo-daily"],
            )
        if current.day == 10 and current < date(2026, 8, 1):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:gym",
                account="Amex Platinum",
                amount=680,
                type="expense",
                date=current,
                category="Fitness",
                description="Gym membership",
                tags=["fixed", "demo-daily"],
            )
        if current.day == 25:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:salary",
                account="HSBC One",
                amount=42000,
                type="income",
                date=current,
                category="Salary",
                description="Monthly salary",
                tags=["income", "demo-daily"],
            )
        if current in (date(2025, 12, 28), date(2026, 4, 28)):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:side-project",
                account="HSBC One",
                amount=8500,
                type="income",
                date=current,
                category="Side Project",
                description="Side project payout",
                tags=["income", "demo-daily"],
            )
        if current.day == 25:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:card-payment",
                account="HSBC One",
                counter_account="Amex Platinum",
                amount=rng.choice([5200, 6500, 7800, 8600]),
                type="transfer",
                date=current,
                category=None,
                description="Credit card autopay",
                tags=["demo-daily", "card-payment"],
            )
        if current.day == 26:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:savings",
                account="HSBC One",
                counter_account="Emergency Savings",
                amount=5000,
                type="transfer",
                date=current,
                category=None,
                description="Automatic savings transfer",
                tags=["demo-daily", "savings"],
            )
        if current.day == 5:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{month_key}:education-loan",
                account="HSBC One",
                amount=2500,
                type="expense",
                date=current,
                category="Loan Payment",
                description="Education loan payment",
                tags=["fixed", "demo-daily"],
            )
        if current in (
            date(2025, 11, 16),
            date(2026, 1, 18),
            date(2026, 3, 15),
        ):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:wechat-dining",
                account="WeChat Pay",
                amount=rng.choice([86, 128, 216]),
                currency="CNY",
                type="expense",
                date=current,
                category="Dining",
                description="Shenzhen dinner",
                tags=["exceptional", "demo-daily", "cross-border"],
            )
        if current in (date(2025, 12, 22), date(2026, 4, 19)):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:suica-transport",
                account="Suica",
                amount=rng.choice([980, 1460, 2200]),
                currency="JPY",
                type="expense",
                date=current,
                category="Transport",
                description="Tokyo metro and JR rides",
                tags=["exceptional", "demo-daily", "cross-border"],
            )

        if weekday in (0, 2, 4):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:coffee",
                account="Amex Platinum",
                amount=money(rng.uniform(32, 58)),
                type="expense",
                date=current,
                category="Coffee",
                description=rng.choice(MERCHANTS["Coffee"]),
                tags=["daily", "demo-daily"],
            )

        if not is_weekend:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:lunch",
                account="Amex Platinum",
                amount=money(rng.uniform(58, 128)),
                type="expense",
                date=current,
                category="Dining",
                description=rng.choice(MERCHANTS["Dining"]),
                tags=["daily", "demo-daily"],
            )
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:mtr",
                account="Octopus",
                amount=money(rng.uniform(18, 42)),
                type="expense",
                date=current,
                category="Transport",
                description=rng.choice(
                    ["MTR commute", "MTR and tram", "Minibus transfer"]
                ),
                tags=["daily", "demo-daily"],
            )
            if weekday in (1, 3) and rng.random() < 0.55:
                is_social_dinner = rng.random() < 0.28
                add_row(
                    rows,
                    ref=f"{REF_PREFIX}:{day_key}:dinner",
                    account="Amex Platinum",
                    amount=money(rng.uniform(96, 220)),
                    type="expense",
                    date=current,
                    category="Dining",
                    description=(
                        rng.choice(SOCIAL_DINING_DESCRIPTIONS)
                        if is_social_dinner
                        else rng.choice(
                            ["Simple dinner", "Dinner after work", "Takeaway"]
                        )
                    ),
                    tags=[
                        "daily",
                        "demo-daily",
                        *(["social"] if is_social_dinner else []),
                    ],
                )
        else:
            is_social_brunch = rng.random() < 0.22 or current == END_DATE
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:brunch",
                account="Amex Platinum",
                amount=money(rng.uniform(120, 280)),
                type="expense",
                date=current,
                category="Dining",
                description=(
                    rng.choice(SOCIAL_DINING_DESCRIPTIONS)
                    if is_social_brunch
                    else rng.choice(["Weekend brunch", "Cafe brunch", "Dim sum brunch"])
                ),
                tags=[
                    "daily",
                    "demo-daily",
                    *(["social"] if is_social_brunch else []),
                ],
            )
            if rng.random() < 0.65:
                add_row(
                    rows,
                    ref=f"{REF_PREFIX}:{day_key}:groceries",
                    account="HSBC One",
                    amount=money(rng.uniform(260, 720)),
                    type="expense",
                    date=current,
                    category="Groceries",
                    description=rng.choice(MERCHANTS["Groceries"]),
                    tags=["daily", "demo-daily"],
                )
            if rng.random() < 0.45:
                add_row(
                    rows,
                    ref=f"{REF_PREFIX}:{day_key}:social",
                    account="Amex Platinum",
                    amount=money(rng.uniform(180, 520)),
                    type="expense",
                    date=current,
                    category="Entertainment",
                    description=rng.choice(MERCHANTS["Entertainment"]),
                    tags=["exceptional", "demo-daily", "social"],
                )

        if current.weekday() == 0:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:octopus-topup",
                account="HSBC One",
                counter_account="Octopus",
                amount=200,
                type="transfer",
                date=current,
                category=None,
                description="Octopus top-up",
                tags=["demo-daily", "transport"],
            )

        if current.day in (6, 20) and rng.random() < 0.75:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:personal-care",
                account="Amex Platinum",
                amount=money(rng.uniform(120, 480)),
                type="expense",
                date=current,
                category="Personal Care",
                description=rng.choice(MERCHANTS["Personal Care"]),
                tags=["daily", "demo-daily"],
            )
        if current.day in (12, 28) and rng.random() < 0.5:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:shopping",
                account="Amex Platinum",
                amount=money(rng.uniform(280, 1280)),
                type="expense",
                date=current,
                category="Shopping",
                description=rng.choice(MERCHANTS["Shopping"]),
                tags=["exceptional", "demo-daily"],
            )
        if current in (date(2025, 11, 14), date(2026, 1, 9), date(2026, 3, 6)):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:healthcare",
                account="HSBC One",
                amount=rng.choice([260, 480, 820]),
                type="expense",
                date=current,
                category="Healthcare",
                description=rng.choice(MERCHANTS["Healthcare"]),
                tags=["exceptional", "demo-daily"],
            )
        if current in (date(2025, 12, 21), date(2026, 2, 12), date(2026, 4, 18)):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:travel",
                account="Amex Platinum",
                amount=rng.choice([780, 1680, 3200]),
                type="expense",
                date=current,
                category="Travel",
                description=rng.choice(MERCHANTS["Travel"]),
                tags=["exceptional", "demo-daily"],
            )
        if current in (date(2025, 12, 24), date(2026, 2, 10)):
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:gift",
                account="Amex Platinum",
                amount=rng.choice([420, 680, 980]),
                type="expense",
                date=current,
                category="Gifts",
                description="Gift for family",
                tags=["exceptional", "demo-daily"],
            )

    for row in build_subscription_payment_rows(end_date):
        add_row(rows, **row)

    for row in RECENT_TOP_UP_ROWS:
        if row["date"] <= end_date:
            add_row(rows, **row)

    rows.extend(build_extension_rows(end_date))
    for row in rows:
        row["tags"] = business_tags(row["tags"])

    return sorted(rows, key=lambda row: (row["date"], row["ref"]))


async def insert_rows(
    rows: list[dict[str, object]],
    *,
    reset_demo: bool = False,
    owner_user_id: str | None = None,
    end_date: date = END_DATE,
) -> tuple[int, int, int]:
    """Write one isolated demo atomically, including recurring source bindings."""
    from vestry.market.engine import MarketDataEngine

    if reset_demo and owner_user_id is not None:
        raise ValueError("reset_demo is limited to the local demo login")
    user_id = str(UUID(owner_user_id)) if owner_user_id else await ensure_user()
    market_data_provider = MarketDataEngine()
    async with session_scope() as session:
        with ledger_unit_of_work_scope(session):
            deleted_ledgers = 0
            if reset_demo:
                deleted_ledgers = await reset_demo_ledgers(session, user_id)
            ledger = await ensure_ledger(session, user_id)
            count_query = (
                select(func.count())
                .select_from(CurrentTransactionModel)
                .where(CurrentTransactionModel.ledger_id == ledger.id)
            )
            before_count = await session.scalar(count_query)
            await ensure_fx_rates(session, ledger.id)
            accounts = await ensure_accounts(session, ledger.id)
            categories = await ensure_categories(session, ledger.id)
            subscriptions = await ensure_subscriptions(
                session,
                ledger.id,
                accounts,
                categories,
                market_data_provider=market_data_provider,
                owner_user_id=user_id,
                end_date=end_date,
            )
            subscription_occurrences = {}
            bound_dates = {}
            for subscription_id in subscriptions.values():
                revisions, bindings, pauses = await load_subscription_schedule_state(
                    session, subscription_id
                )
                subscription_occurrences[subscription_id] = {
                    occurrence.due_date: occurrence
                    for occurrence in project_occurrences(
                        subscription_id=str(subscription_id),
                        revisions=revisions,
                        pauses=pauses,
                        start=START_DATE,
                        end=end_date,
                    )
                }
                bound_dates[subscription_id] = {
                    binding.due_date for binding in bindings
                }
            transaction_module = LedgerTransactionModule(
                ledger_id=str(ledger.id),
                owner_user_id=user_id,
                market_data_provider=market_data_provider,
            )
            existing_refs = dict(
                (
                    await session.execute(
                        select(
                            CurrentTransactionModel.external_ref,
                            CurrentTransactionModel.id,
                        ).where(
                            CurrentTransactionModel.ledger_id == ledger.id,
                            CurrentTransactionModel.external_ref.is_not(None),
                        )
                    )
                ).all()
            )
            skipped = 0
            for row in rows:
                ref = str(row["ref"])
                tx_type = str(row["type"])
                category_id = (
                    categories[(str(row["category"]), tx_type)]
                    if row.get("category")
                    else None
                )
                account_id = str(accounts[str(row["account"])])
                counter_account_id = (
                    str(accounts[str(row["counter_account"])])
                    if row.get("counter_account")
                    else None
                )
                subscription_id = subscriptions.get(str(row.get("subscription") or ""))
                occurrence = None
                if subscription_id is not None:
                    occurrence = subscription_occurrences[subscription_id].get(
                        row["date"]
                    )
                    if occurrence is None:
                        raise ValueError(
                            f"Demo charge is outside the stored schedule: {ref}"
                        )
                    ref = occurrence.occurrence_key
                    if row["date"] in bound_dates[subscription_id]:
                        skipped += 1
                        continue
                    legacy_ref = (
                        f"subscription:{subscription_id}:{row['date'].isoformat()}"
                    )
                    if legacy_ref in existing_refs:
                        # Bind the prior seed's exact source without reposting it.
                        existing_refs[ref] = existing_refs[legacy_ref]
                    payload = build_subscription_charge_payload(
                        subscription_id=str(subscription_id),
                        occurrence_key=ref,
                        name=str(row["description"]),
                        amount=money(float(row["amount"])),
                        billing_currency=str(row.get("currency", "HKD")),
                        settlement_account_id=account_id,
                        settlement_currency="HKD",
                        category_id=str(category_id),
                        posted_date=row["date"],
                        tags=business_tags(row["tags"]),
                    )
                else:
                    payload = {
                        "type": tx_type,
                        "amount": money(float(row["amount"])),
                        "currency": str(row.get("currency", "HKD")),
                        "date": row["date"],
                        "transaction_date": row["date"],
                        "description": str(row["description"]),
                        "tags": business_tags(row["tags"]),
                        "external_ref": ref,
                        "idempotency_key": f"demo-seed:{ref}",
                        "category_id": str(category_id)
                        if category_id is not None
                        else None,
                        "source_account_id": account_id
                        if tx_type != "income"
                        else None,
                        "destination_account_id": account_id
                        if tx_type == "income"
                        else counter_account_id,
                    }
                if ref in existing_refs:
                    transaction_id = existing_refs[ref]
                    skipped += 1
                else:
                    result = await transaction_module.create(
                        payload,
                        session=session,
                        ledger_id=ledger.id,
                    )
                    transaction_id = UUID(result["transaction"]["id"])
                    existing_refs[ref] = transaction_id
                if occurrence is not None:
                    session.add(
                        SubscriptionOccurrenceBindingModel(
                            subscription_id=subscription_id,
                            schedule_revision_id=UUID(occurrence.schedule_revision_id),
                            occurrence_key=ref,
                            due_date=row["date"],
                            transaction_id=transaction_id,
                        )
                    )
                    bound_dates[subscription_id].add(row["date"])
            await ensure_installments(
                ledger_id=ledger.id,
                owner_user_id=user_id,
                accounts=accounts,
                categories=categories,
                market_data_provider=market_data_provider,
                end_date=end_date,
            )
            await ensure_goals(
                ledger_id=ledger.id,
                owner_user_id=user_id,
                accounts=accounts,
                market_data_provider=market_data_provider,
                end_date=end_date,
            )
            await session.flush()
            inserted = await session.scalar(count_query) - before_count
    return inserted, skipped, deleted_ledgers


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--owner-user-id",
        type=UUID,
        help="Isolated fixture owner UUID, for cloud tests without local demo login.",
    )
    parser.add_argument("--as-of", type=date.fromisoformat, default=END_DATE)
    parser.add_argument(
        "--reset-demo",
        action="store_true",
        help="Delete and rebuild only ledgers owned by the local demo user.",
    )
    args = parser.parse_args()

    if args.as_of < START_DATE or args.as_of > END_DATE:
        parser.error(f"--as-of must be between {START_DATE} and {END_DATE}")
    rows = build_rows(args.as_of)
    if args.dry_run:
        totals = {}
        for row in rows:
            if row["type"] == "expense":
                currency = row.get("currency", "HKD")
                totals[currency] = totals.get(currency, Decimal("0")) + Decimal(
                    str(row["amount"])
                )
        print(
            json.dumps(
                {
                    "rows": len(rows),
                    "start": str(START_DATE),
                    "as_of": str(args.as_of),
                    "expense_totals_original_currency": {
                        key: str(value) for key, value in totals.items()
                    },
                    "subscriptions": sum(
                        spec.billing_anchor_date <= args.as_of
                        for spec in SUBSCRIPTION_SPECS
                    ),
                    "installments": sum(
                        spec.start_date <= args.as_of for spec in INSTALLMENT_SPECS
                    ),
                    "goals": sum(
                        spec["definition"]["effective_from"] <= args.as_of
                        for spec in build_goal_definitions()
                    ),
                },
                indent=2,
            )
        )
        return
    if args.reset_demo and args.owner_user_id is not None:
        parser.error(
            "--reset-demo is limited to the local demo login; omit --owner-user-id"
        )
    await initialize_ledger_engine()
    inserted, skipped, deleted_ledgers = await insert_rows(
        rows,
        reset_demo=args.reset_demo,
        owner_user_id=str(args.owner_user_id) if args.owner_user_id else None,
        end_date=args.as_of,
    )
    print(
        f"inserted={inserted} skipped={skipped} generated={len(rows)} "
        f"deleted_demo_ledgers={deleted_ledgers}"
    )


if __name__ == "__main__":
    asyncio.run(main())
