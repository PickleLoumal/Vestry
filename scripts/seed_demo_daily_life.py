"""Seed realistic day-level spending for the isolated demo account.

The shape is calibrated to a Hong Kong young professional:
- mostly small daily food and transport transactions,
- weekly groceries and Octopus top-ups,
- monthly utilities/subscriptions,
- occasional healthcare, social, clothing, and travel-related spikes.

Default mode is additive and idempotent. ``--reset-demo`` deletes and rebuilds
only the ledgers owned by the local ``demo`` user.
"""

from __future__ import annotations

import argparse
import asyncio
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.application.services.users import UserService
from vestry.infrastructure.rag.memory import MemoryService
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardProfileModel,
    FxRateModel,
    LedgerModel,
    TransactionModel,
)

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "Demo123456!"
DEMO_LEDGER_NAME = "Demo Ledger"
START_DATE = date(2025, 11, 1)
END_DATE = date(2026, 5, 4)
SEED = 20260504
REF_PREFIX = "demo-daily"


@dataclass(frozen=True)
class AccountSpec:
    name: str
    type: str
    subtype: str | None
    currency: str
    opening_balance: Decimal
    display_order: int
    card_network: str = "generic"
    credit_card: dict[str, object] | None = None


ACCOUNT_SPECS = (
    AccountSpec("HSBC One", "asset", "checking", "HKD", Decimal("88000.00"), 0),
    AccountSpec("Cash Wallet", "asset", "cash", "HKD", Decimal("3200.00"), 1),
    AccountSpec("Octopus", "asset", "cash", "HKD", Decimal("450.00"), 2),
    AccountSpec("WeChat Pay", "asset", "cash", "CNY", Decimal("1800.00"), 3),
    AccountSpec("Suica", "asset", "cash", "JPY", Decimal("12000.00"), 4),
    AccountSpec(
        "Emergency Savings", "asset", "savings", "HKD", Decimal("62000.00"), 5
    ),
    AccountSpec(
        "Investment Account", "asset", "savings", "HKD", Decimal("138000.00"), 6
    ),
    AccountSpec(
        "Amex Platinum",
        "liability",
        "credit_card",
        "HKD",
        Decimal("-6200.00"),
        7,
        "visa",
        {
            "issuer": "American Express",
            "credit_limit": Decimal("80000.00"),
            "statement_day": 20,
            "payment_due_day": 10,
            "grace_period_days": 21,
            "autopay_mode": "statement_balance",
            "minimum_payment_rule": "issuer_default",
        },
    ),
    AccountSpec(
        "Education Loan", "liability", "loan", "HKD", Decimal("-42000.00"), 8
    ),
)

CATEGORY_SPECS = (
    ("Salary", "income"),
    ("Side Project", "income"),
    ("Rent", "expense"),
    ("Utilities", "expense"),
    ("Internet & Mobile", "expense"),
    ("Dining", "expense"),
    ("Coffee", "expense"),
    ("Groceries", "expense"),
    ("Transport", "expense"),
    ("Software", "expense"),
    ("Fitness", "expense"),
    ("Healthcare", "expense"),
    ("Entertainment", "expense"),
    ("Personal Care", "expense"),
    ("Shopping", "expense"),
    ("Gifts", "expense"),
    ("Travel", "expense"),
    ("Loan Payment", "expense"),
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
    "Groceries": ["Wellcome", "Market Place", "Don Don Donki", "M&S Food"],
    "Transport": ["MTR ride", "Minibus", "Taxi after dinner", "Airport Express"],
    "Entertainment": ["Movie night", "Cocktails with friends", "Exhibition ticket"],
    "Shopping": ["Muji household items", "Uniqlo basics", "Bookstore purchase"],
    "Personal Care": ["Haircut", "Skincare refill", "Laundry"],
    "Healthcare": ["Clinic visit", "Pharmacy", "Dental cleaning"],
    "Travel": ["Shenzhen day trip", "Weekend ferry", "Japan trip deposit"],
}

MONTHS = tuple(
    (year, month)
    for year, start_month, end_month in ((2025, 11, 12), (2026, 1, 5))
    for month in range(start_month, end_month + 1)
)


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2))).quantize(Decimal("0.01"))


def daterange(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


async def ensure_user() -> str:
    memory = MemoryService()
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
        .where(LedgerModel.owner_user_id == user_id)
        .order_by(LedgerModel.created_at.asc())
        .limit(1)
    )
    if ledger is not None:
        if ledger.name != DEMO_LEDGER_NAME:
            ledger.name = DEMO_LEDGER_NAME
        return ledger
    ledger = LedgerModel(
        name=DEMO_LEDGER_NAME,
        base_currency="HKD",
        owner_user_id=user_id,
    )
    session.add(ledger)
    await session.flush()
    return ledger


async def reset_demo_ledgers(session, user_id: str) -> int:
    ledgers = (
        await session.execute(
            select(LedgerModel).where(LedgerModel.owner_user_id == user_id)
        )
    ).scalars().all()
    for ledger in ledgers:
        await session.delete(ledger)
    await session.flush()
    return len(ledgers)


async def ensure_fx_rates(session, ledger_id: UUID) -> None:
    as_of = datetime.combine(START_DATE, datetime.min.time(), tzinfo=timezone.utc)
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
                subtype=spec.subtype,
                currency=spec.currency,
                opening_balance=spec.opening_balance,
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
    for name, category_type in CATEGORY_SPECS:
        category = existing.get((name, category_type))
        if category is None:
            category = CategoryModel(
                ledger_id=ledger_id,
                name=name,
                type=category_type,
                is_budgetable=category_type == "expense",
            )
            session.add(category)
            await session.flush()
        out[(name, category_type)] = category.id
    return out


def add_row(rows: list[dict[str, object]], **row: object) -> None:
    rows.append(row)


def build_rows() -> list[dict[str, object]]:
    rng = random.Random(SEED)
    rows: list[dict[str, object]] = []

    for current in daterange(START_DATE, END_DATE):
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
                amount=rng.choice([520, 610, 740, 830]),
                type="expense",
                date=current,
                category="Utilities",
                description="Electricity and water bill",
                tags=["fixed", "demo-daily"],
            )
        if current.day == 7:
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
                    ["iCloud storage", "Notion", "ChatGPT", "Spotify"]
                ),
                tags=["fixed", "demo-daily"],
            )
        if current.day == 10:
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
                add_row(
                    rows,
                    ref=f"{REF_PREFIX}:{day_key}:dinner",
                    account="Amex Platinum",
                    amount=money(rng.uniform(96, 220)),
                    type="expense",
                    date=current,
                    category="Dining",
                    description=rng.choice(
                        ["Simple dinner", "Dinner after work", "Takeaway"]
                    ),
                    tags=["daily", "demo-daily"],
                )
        else:
            add_row(
                rows,
                ref=f"{REF_PREFIX}:{day_key}:brunch",
                account="Amex Platinum",
                amount=money(rng.uniform(120, 280)),
                type="expense",
                date=current,
                category="Dining",
                description=rng.choice(
                    ["Weekend brunch", "Cafe brunch", "Dim sum brunch"]
                ),
                tags=["daily", "demo-daily"],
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
                    tags=["exceptional", "demo-daily"],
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

    return rows


async def insert_rows(
    rows: list[dict[str, object]],
    *,
    reset_demo: bool = False,
) -> tuple[int, int, int]:
    user_id = await ensure_user()
    async with session_scope() as session:
        deleted_ledgers = 0
        if reset_demo:
            deleted_ledgers = await reset_demo_ledgers(session, user_id)
        ledger = await ensure_ledger(session, user_id)
        await ensure_fx_rates(session, ledger.id)
        accounts = await ensure_accounts(session, ledger.id)
        categories = await ensure_categories(session, ledger.id)
        writer = TransactionWriteService(
            ledger_id=str(ledger.id),
            profile_signals=None,
            profile_user_id=user_id,
        )
        existing_refs = set(
            (
                await session.execute(
                    select(TransactionModel.external_ref).where(
                        TransactionModel.ledger_id == ledger.id,
                        TransactionModel.external_ref.like(f"{REF_PREFIX}:%"),
                    )
                )
            ).scalars()
        )
        inserted = 0
        skipped = 0
        for row in rows:
            ref = str(row["ref"])
            if ref in existing_refs:
                skipped += 1
                continue
            tx_type = str(row["type"])
            category_id = None
            if row.get("category"):
                category_id = categories[(str(row["category"]), tx_type)]
            account_id = str(accounts[str(row["account"])])
            counter_account_id = (
                str(accounts[str(row["counter_account"])] )
                if row.get("counter_account")
                else None
            )
            payload = {
                "type": tx_type,
                "amount": money(float(row["amount"])),
                "currency": str(row.get("currency", "HKD")),
                "date": row["date"],
                "transaction_date": row["date"],
                "description": str(row["description"]),
                "tags": list(row["tags"]),
                "external_ref": ref,
                "category_id": str(category_id) if category_id is not None else None,
                "source_account_id": account_id if tx_type != "income" else None,
                "destination_account_id": (
                    account_id if tx_type == "income" else counter_account_id
                ),
            }
            await writer.create_transaction(
                payload,
                session=session,
                ledger_id=ledger.id,
            )
            inserted += 1
        await session.flush()
    return inserted, skipped, deleted_ledgers


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--reset-demo",
        action="store_true",
        help="Delete and rebuild only ledgers owned by the local demo user.",
    )
    args = parser.parse_args()

    await initialize_ledger_engine()
    rows = build_rows()
    if args.dry_run:
        total_expense = sum(
            float(row["amount"]) for row in rows if row["type"] == "expense"
        )
        print(f"rows={len(rows)} expense_total={total_expense:.2f}")
        print(f"first={rows[0]}")
        print(f"last={rows[-1]}")
        return
    inserted, skipped, deleted_ledgers = await insert_rows(
        rows,
        reset_demo=args.reset_demo,
    )
    print(
        f"inserted={inserted} skipped={skipped} generated={len(rows)} "
        f"deleted_demo_ledgers={deleted_ledgers}"
    )


if __name__ == "__main__":
    asyncio.run(main())
