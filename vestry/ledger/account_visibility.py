"""Canonical visibility predicates for Ledger accounts."""

from __future__ import annotations

from datetime import date

from sqlalchemy import and_, exists, func, or_

from vestry.ledger.business_date import ledger_business_date, resolve_ledger_timezone
from vestry.ledger.models import AccountModel, GoalFundingBindingModel


def active_goal_funding_binding_exists():
    """Return the correlated predicate for an account's active Goal binding."""

    return exists().where(
        GoalFundingBindingModel.funding_account_id == AccountModel.id,
        GoalFundingBindingModel.ledger_id == AccountModel.ledger_id,
        GoalFundingBindingModel.active_binding.is_(True),
    )


def user_or_active_goal_funding_account():
    """Expose user accounts and only actively bound Goal-owned system accounts."""

    return or_(
        AccountModel.is_system.is_(False),
        and_(
            AccountModel.is_system.is_(True),
            AccountModel.system_purpose == "goal_funding",
            active_goal_funding_binding_exists(),
        ),
    )


def user_or_goal_funding_account_visible_as_of(as_of: date):
    """Expose Goal accounts that were live at a historical balance date."""

    timezone_name = resolve_ledger_timezone().key
    return or_(
        AccountModel.is_system.is_(False),
        and_(
            AccountModel.is_system.is_(True),
            AccountModel.system_purpose == "goal_funding",
            or_(
                active_goal_funding_binding_exists(),
                and_(
                    AccountModel.archived_at.is_not(None),
                    func.date(func.timezone(timezone_name, AccountModel.archived_at))
                    > as_of,
                ),
            ),
        ),
    )


def account_lifetime_visible_as_of(
    account: AccountModel,
    *,
    as_of: date | None,
) -> bool:
    """Apply known business-date boundaries in the active ledger timezone."""

    if account.is_system and account.system_purpose != "goal_funding":
        return False
    if as_of is None:
        return account.archived_at is None
    start_date = ledger_business_date(account.created_at)
    # A user account may be imported after its opening balance's business date.
    # Recording time must not hide that known historical position. Goal-owned
    # accounts still begin at creation, when their managed lifecycle starts.
    if not account.is_system and account.opening_balance_as_of is not None:
        start_date = min(start_date, account.opening_balance_as_of)
    if start_date > as_of:
        return False
    return (
        account.archived_at is None or ledger_business_date(account.archived_at) > as_of
    )
