from datetime import date, datetime, timezone
from types import SimpleNamespace

from vestry.ledger.repositories.analytics import _net_worth_account_visible_as_of


def _account(
    *,
    created_at: datetime,
    archived_at: datetime | None,
    is_system: bool,
    system_purpose: str | None,
):
    return SimpleNamespace(
        created_at=created_at,
        archived_at=archived_at,
        is_system=is_system,
        system_purpose=system_purpose,
    )


def test_rebound_virtual_account_remains_visible_in_pre_rebind_position() -> None:
    old_virtual = _account(
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        archived_at=datetime(2026, 3, 15, tzinfo=timezone.utc),
        is_system=True,
        system_purpose="goal_funding",
    )
    replacement_virtual = _account(
        created_at=datetime(2026, 3, 15, tzinfo=timezone.utc),
        archived_at=None,
        is_system=True,
        system_purpose="goal_funding",
    )

    assert _net_worth_account_visible_as_of(
        old_virtual,
        as_of=date(2026, 2, 28),
    )
    assert not _net_worth_account_visible_as_of(
        replacement_virtual,
        as_of=date(2026, 2, 28),
    )
    assert not _net_worth_account_visible_as_of(
        old_virtual,
        as_of=date(2026, 3, 31),
    )
    assert _net_worth_account_visible_as_of(
        replacement_virtual,
        as_of=date(2026, 3, 31),
    )


def test_real_accounts_use_the_same_created_and_archived_lifetime_rule() -> None:
    account = _account(
        created_at=datetime(2026, 1, 10, tzinfo=timezone.utc),
        archived_at=datetime(2026, 4, 1, tzinfo=timezone.utc),
        is_system=False,
        system_purpose=None,
    )

    assert not _net_worth_account_visible_as_of(account, as_of=date(2026, 1, 9))
    assert _net_worth_account_visible_as_of(account, as_of=date(2026, 3, 31))
    assert not _net_worth_account_visible_as_of(account, as_of=date(2026, 4, 1))
