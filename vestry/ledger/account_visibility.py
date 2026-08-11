"""Canonical visibility predicates for Ledger accounts."""

from __future__ import annotations

from datetime import date

from sqlalchemy import and_, exists, func, or_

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

    return or_(
        AccountModel.is_system.is_(False),
        and_(
            AccountModel.is_system.is_(True),
            AccountModel.system_purpose == "goal_funding",
            or_(
                active_goal_funding_binding_exists(),
                and_(
                    AccountModel.archived_at.is_not(None),
                    func.date(AccountModel.archived_at) > as_of,
                ),
            ),
        ),
    )
