"""Read one financial projection basis inside the VQL ledger snapshot.

Positions and realized flows end at the close of as_of. Future booked postings
cover (as_of, end_date]. Outstanding obligations already due have unknown
settlement timing. This read does not post transactions, update statement
identities or mutate a schedule.
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from vestry.application.services.installment_policy import (
    installment_occurrence_key,
    installment_posting_reference,
)
from vestry.domain.cash_projection import CashEvent, ProjectionBasis
from vestry.ledger.account_visibility import account_lifetime_visible_as_of
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import CashFlowWindow
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardStatementModel,
    SubscriptionOccurrenceBindingModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.payment_obligations import (
    ObligationQueryScope,
    project_card_statement_obligation,
    project_installment_obligations,
    project_subscription_obligations,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.services.credit_card_statement_projection import (
    project_credit_card_statement,
)
from vestry.ledger.services.posted_flow import posted_flow_relation
from vestry.ledger.tenancy import get_ledger_owner_user_id, get_resolved_ledger
from vestry.market.tools import MarketDataProvider


def _cash_timing(account: AccountModel, day: date) -> dict:
    if account.type != "asset":
        # A card charge is not a bank debit. Neither a cycle estimate nor a
        # contractual due date establishes how/when it will actually be paid.
        return {"cash_date": None}
    if not (
        account.is_liquid
        and account.include_in_net_worth
        and account_lifetime_visible_as_of(account, as_of=day)
    ):
        return {"cash_date": None, "cash_excluded": True}
    return {"cash_date": day}


def _installment_keys(plans):
    """Use the original schedule to link late, early and regular postings."""
    keys = {}
    for plan in plans:
        for entry in plan["schedule"]:
            number = entry["sequence"]
            key = installment_occurrence_key(
                plan["id"], number, date.fromisoformat(entry["due_date"])
            )
            keys[installment_posting_reference(plan["id"], number)] = (
                key,
                "principal" if plan["source_transaction_id"] else "expense",
            )
            keys[installment_posting_reference(plan["id"], number, fee=True)] = (
                installment_occurrence_key(
                    plan["id"], number, date.fromisoformat(entry["due_date"]), fee=True
                ),
                "expense",
            )
    return keys


async def _bookings(session, ledger, accounts, scope, issues, plans):
    """One event per economically relevant posting, including transfer fees."""
    source = posted_flow_relation(
        ledger_id=ledger.ledger_id,
        start_date=scope.as_of + timedelta(days=1),
        end_date=scope.horizon_date,
    ).subquery()
    binding = SubscriptionOccurrenceBindingModel
    origin = TransactionSourceIdentityModel
    keys = _installment_keys(plans)
    statement = (
        select(source, binding.occurrence_key, origin.provider, origin.external_id)
        .outerjoin(binding, binding.transaction_id == source.c.transaction_id)
        .outerjoin(
            origin,
            (origin.transaction_id == source.c.transaction_id)
            & (origin.ledger_id == ledger.ledger_id)
            & origin.is_primary.is_(True),
        )
    )
    for row in await session.execute(statement):
        account = accounts[str(row.account_id)]
        timing = _cash_timing(account, row.occurred_at)
        kind = row.flow_type
        if kind is None:
            if timing["cash_date"] is None:
                continue
            kind = "transfer_in" if row.amount_signed > 0 else "transfer_out"
        key = f"transaction:{row.transaction_id}:{row.posting_role}"
        if row.posting_role == "settlement":
            if row.occurrence_key:
                key = row.occurrence_key
            elif row.provider == "subscription" and row.external_id:
                key = row.external_id
            elif row.provider in ("installment", "installment_fee"):
                key, kind = keys.get(row.external_id, (key, kind))
        if row.provider == "credit_card_payment" and row.posting_role == "source":
            kind = "principal"
        if row.currency != ledger.reporting_currency:
            issues.append(f"currency_mismatch:{key}:{row.currency}")
            continue
        yield CashEvent(
            occurrence_key=key,
            source="transaction",
            source_id=str(row.transaction_id),
            posted=True,
            kind=kind,
            amount=abs(row.amount_signed),
            account_id=str(row.account_id),
            posting_date=row.occurred_at,
            exclude_from_ei=row.exclude_from_ei,
            exclude_from_budget=row.exclude_from_budget,
            **timing,
        )


async def _recurring(provider, accounts, scope, currency, issues, plans):
    """Use the same occurrence projectors as the payment and subscription views."""
    subscriptions = LedgerSubscriptionRepository(market_data_provider=provider)
    for rows, project in (
        (
            await subscriptions.list(as_of=scope.as_of, active_only=False),
            project_subscription_obligations,
        ),
        (plans, project_installment_obligations),
    ):
        for row in rows:
            if row.get("status") == "needs_repair":
                issues.append(f"installment_needs_repair:{row['id']}")
                continue
            if row.get("status", "active") != "active":
                continue
            account = accounts[row["account_id"]]
            try:
                obligations = project(
                    row, scope=scope, account_name=account.name, category=None
                )
            except (ValueError, RuntimeError):
                issues.append(f"invalid_schedule:{row['id']}")
                continue
            for item in obligations:
                if item.currency != currency or account.currency != currency:
                    issues.append(
                        f"currency_mismatch:{item.occurrence_key}:{item.currency}:{account.currency}"
                    )
                    continue
                fields = dict(
                    source=item.source_type.value,
                    source_id=item.source_id,
                    account_id=item.account_id,
                    posting_date=item.due_date,
                    **_cash_timing(account, item.due_date),
                )
                if item.due_date <= scope.as_of:
                    fields["cash_date"] = None
                # Match the two journal entries created by installment posting.
                # The financing fee has independent inclusion flags even when
                # the purchase principal was already recognized in full.
                fee = Decimal(0)
                if item.source_type == "installment":
                    sequence = item.detail_snapshot["payment_number"]
                    fee = Decimal(row["schedule"][sequence - 1]["fee"])
                if fee:
                    yield CashEvent(
                        occurrence_key=installment_occurrence_key(
                            item.source_id, sequence, item.due_date, fee=True
                        ),
                        amount=fee,
                        kind="expense",
                        **fields,
                    )
                if item.amount > fee:
                    yield CashEvent(
                        occurrence_key=item.occurrence_key,
                        amount=item.amount - fee,
                        kind="principal"
                        if row.get("source_transaction_id")
                        else "expense",
                        exclude_from_ei=row.get("exclude_from_ei", False),
                        exclude_from_budget=row.get("exclude_from_budget", False),
                        **fields,
                    )


async def _bills(session, accounts, scope, currency, issues):
    """Separate recognized debt from permission to assume its payment date."""
    cards = [
        a
        for a in accounts.values()
        if a.type == "credit_card"
        and account_lifetime_visible_as_of(a, as_of=scope.as_of)
    ]
    if not cards:
        return
    # Use the same statement allocator as card history, incorporating future
    # dated payments already booked. Reminder suppression does not erase debt.
    drafts = await CreditCardStatementRepository().project_statements(
        session, cards, scope.horizon_date
    )
    model = CreditCardStatementModel
    recorded = {
        (row.account_id, row.closing_date): row
        for row in await session.scalars(
            select(model).where(model.account_id.in_([card.id for card in cards]))
        )
    }
    for card in cards:
        profile = card.credit_card_profile
        if (
            profile is None
            or profile.statement_day is None
            or profile.payment_due_day is None
        ):
            issues.append(f"missing_card_schedule:{card.id}")
        covered = Decimal(0)
        for draft in sorted(drafts[card.id], key=lambda d: d.cycle.due_date):
            day, close = draft.cycle.due_date, draft.cycle.closing_date
            if day > scope.horizon_date:
                continue
            row = recorded.get((card.id, close))
            state = project_credit_card_statement(
                statement_balance=draft.statement_balance,
                settled_amount=draft.settled_amount,
                closing_date=close,
                due_date=day,
                manual_close_date=row.manual_close_date if row else None,
                as_of=scope.as_of,
                currency=card.currency,
            )
            if not state.remaining_due:
                continue
            item = project_card_statement_obligation(
                {
                    "id": str(row.id) if row else f"{card.id}:{close}",
                    "account_id": str(card.id),
                    "remaining_due": state.remaining_due,
                },
                scope=scope,
                due_date=day,
                account_name=card.name,
                currency=card.currency,
                covered_statement_amount=covered,
            )
            covered = max(covered, state.remaining_due)
            if not item.amount:
                continue
            if not state.recommendation_allowed:
                issues.append(f"{state.reminder_reason}:{item.occurrence_key}")
                continue
            if card.currency != currency:
                issues.append(
                    f"currency_mismatch:{item.occurrence_key}:{card.currency}"
                )
                continue
            yield CashEvent(
                occurrence_key=item.occurrence_key,
                source=item.source_type.value,
                source_id=item.source_id,
                account_id=item.account_id,
                kind="principal",
                amount=item.amount,
                posting_date=day,
                cash_date=day if day > scope.as_of else None,
            )


async def read_projection_basis(
    *, provider: MarketDataProvider, start_date: date, as_of: date, end_date: date
) -> ProjectionBasis:
    ledger = get_resolved_ledger(get_ledger_owner_user_id())
    if ledger is None:
        raise ValueError("Ledger projection requires the active VQL ledger snapshot")
    scope = FinancialAnalysisScope.create(
        ledger_id=str(ledger.ledger_id),
        reporting_currency=ledger.reporting_currency,
        window=CashFlowWindow.resolve(
            mode="custom", months=1, as_of=as_of, start_date=start_date, end_date=as_of
        ),
    )
    obligations = ObligationQueryScope.create(
        ledger_id=scope.ledger_id,
        timezone=scope.timezone,
        as_of=as_of,
        horizon_days=(end_date - as_of).days,
        include_overdue=True,
    )
    if end_date <= as_of or end_date != obligations.horizon_date:
        raise ValueError("Ledger projection requires 1 to 365 future calendar days")
    analytics = LedgerAnalyticsRepository(market_data_provider=provider)
    positions = await analytics.get_position_series(position_dates=(as_of,))
    flows = await analytics.get_cashflow_period(
        start_date=start_date, end_date=as_of, buckets=((start_date, as_of),)
    )
    if positions["ledger_id"] != scope.ledger_id or any(
        result["reporting_currency"] != scope.reporting_currency
        for result in (positions, flows)
    ):
        raise ValueError("Ledger projection snapshot scope mismatch")
    position = positions["positions"][as_of]
    issues = []
    cash_issues = []
    async with session_scope() as session:
        accounts = {
            str(account.id): account
            for account in await session.scalars(
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.ledger_id == ledger.ledger_id)
            )
        }
        plans = await LedgerInstallmentRepository(market_data_provider=provider).list(
            active_only=False
        )
        events = [
            event
            for stream in (
                _bookings(session, ledger, accounts, obligations, issues, plans),
                _recurring(
                    provider,
                    accounts,
                    obligations,
                    ledger.reporting_currency,
                    issues,
                    plans,
                ),
                _bills(
                    session,
                    accounts,
                    obligations,
                    ledger.reporting_currency,
                    cash_issues,
                ),
            )
            async for event in stream
        ]
    return ProjectionBasis(
        currency=scope.reporting_currency,
        opening_cash=position["financial_structure"]["signed_liquid_balance"],
        realized_net=flows["income"] - flows["expense"],
        events=tuple(
            sorted(events, key=lambda event: (event.posting_date, event.occurrence_key))
        ),
        issues=tuple(sorted(issues)),
        cash_issues=tuple(sorted(cash_issues)),
        query_scope={
            **scope.metadata(include_fingerprint=False),
            "as_of": as_of.isoformat(),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "opening_basis": "signed_liquid_balance",
            "opening_coverage": position["coverage"]["reason"],
            "future_basis": "future_bookings_and_outstanding_obligations",
            "already_due_policy": "unknown_settlement",
            "statement_policy": "issued_actionable_remaining_due_in_full_on_due_date",
            "obligation_scope": obligations.metadata(),
        },
    )
