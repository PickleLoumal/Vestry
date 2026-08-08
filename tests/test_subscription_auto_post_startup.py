from __future__ import annotations

import pytest

from vestry.ledger.tenancy import get_ledger_owner_user_id, set_ledger_owner_user_id
from vestry.presentation import app as app_module


@pytest.mark.asyncio
async def test_subscription_auto_post_skips_supabase_without_owner_ids(
    monkeypatch,
) -> None:
    class FailingRepository:
        def __init__(self, **_kwargs) -> None:
            raise AssertionError("repository should not be constructed")

    monkeypatch.setattr(
        app_module.settings, "supabase_url", "https://project.supabase.co"
    )
    monkeypatch.setattr(
        app_module.settings,
        "subscription_auto_post_owner_user_ids",
        [],
    )
    monkeypatch.setattr(app_module, "LedgerSubscriptionRepository", FailingRepository)

    result = await app_module._run_subscription_auto_post_once()

    assert result == {
        "posted_count": 0,
        "failure_count": 0,
        "owners_processed": 0,
        "owners": [],
    }


@pytest.mark.asyncio
async def test_subscription_auto_post_runs_each_configured_owner_in_rls_scope(
    monkeypatch,
) -> None:
    owner_1 = "00000000-0000-0000-0000-000000000001"
    owner_2 = "00000000-0000-0000-0000-000000000002"
    seen: list[tuple[str | None, str | None]] = []

    class CapturingRepository:
        def __init__(self, *, owner_user_id: str | None = None, **_kwargs) -> None:
            self.owner_user_id = owner_user_id

        async def run_auto_post(self):
            seen.append((self.owner_user_id, get_ledger_owner_user_id()))
            return {"posted_count": 1}

    set_ledger_owner_user_id(None)
    monkeypatch.setattr(
        app_module.settings, "supabase_url", "https://project.supabase.co"
    )
    monkeypatch.setattr(
        app_module.settings,
        "subscription_auto_post_owner_user_ids",
        [owner_1, owner_2],
    )
    monkeypatch.setattr(app_module, "LedgerSubscriptionRepository", CapturingRepository)

    result = await app_module._run_subscription_auto_post_once()

    assert seen == [(owner_1, owner_1), (owner_2, owner_2)]
    assert result["posted_count"] == 2
    assert result["failure_count"] == 0
    assert result["owners_processed"] == 2
    assert get_ledger_owner_user_id() is None
