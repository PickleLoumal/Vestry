from __future__ import annotations

from unittest.mock import Mock

import pytest

from vestry.ledger.business_date import get_actor_timezone
from vestry.ledger.tenancy import get_ledger_owner_user_id, set_ledger_owner_user_id
from vestry.presentation import app as app_module


@pytest.fixture
def market_data_provider(monkeypatch):
    from vestry.presentation.dependencies import providers

    provider = object()
    monkeypatch.setattr(providers, "get_market_data_engine", lambda: provider)
    return provider


@pytest.mark.asyncio
@pytest.mark.parametrize("supabase_url", [None, "https://project.supabase.co"])
async def test_local_recurring_jobs_only_use_authenticated_accounts(
    monkeypatch, supabase_url
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from vestry.presentation.dependencies import providers

    authenticated = ["signed-in-owner"]

    class Profiles:
        async def list_active_ledger_owner_ids(self):
            raise AssertionError("local jobs must not scan all active profiles")

        async def get_timezone(self, _owner):
            return "Asia/Hong_Kong"

    monkeypatch.setattr(app_module.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(app_module.settings, "supabase_url", supabase_url)
    monkeypatch.setattr(app_module, "ProfileService", Profiles)
    monkeypatch.setattr(
        providers,
        "get_app_update_bus",
        lambda: SimpleNamespace(
            authenticated_user_ids=lambda: tuple(authenticated),
            online_user_ids=lambda: (),
        ),
    )
    post = AsyncMock(return_value={"posted_count": 0, "failure_count": 0})
    monkeypatch.setattr(app_module, "_run_recurring_auto_post_for_owner", post)
    result = await app_module._run_recurring_auto_post_once()
    assert result["owners_processed"] == 1
    post.assert_awaited_once_with(owner_user_id="signed-in-owner")
    authenticated.clear()
    result = await app_module._run_recurring_auto_post_once()
    assert result["owners_processed"] == 0
    assert post.await_count == 1


@pytest.mark.asyncio
async def test_recurring_auto_post_handles_no_active_cloud_users(
    monkeypatch,
) -> None:
    class FailingRepository:
        def __init__(self, **_kwargs) -> None:
            raise AssertionError("repository should not be constructed")

    monkeypatch.setattr(
        app_module.settings, "supabase_url", "https://project.supabase.co"
    )

    class EmptyProfileService:
        async def list_active_ledger_owner_ids(self) -> list[str]:
            return []

    monkeypatch.setattr(app_module, "ProfileService", EmptyProfileService)
    monkeypatch.setattr(app_module, "LedgerSubscriptionRepository", FailingRepository)
    monkeypatch.setattr(app_module, "LedgerInstallmentRepository", FailingRepository)

    result = await app_module._run_recurring_auto_post_once()

    assert result == {
        "posted_count": 0,
        "failure_count": 0,
        "owners_processed": 0,
        "owners": [],
    }


@pytest.mark.asyncio
async def test_recurring_auto_post_runs_both_sources_for_each_owner_scope(
    monkeypatch, market_data_provider,
) -> None:
    owner_1 = "00000000-0000-0000-0000-000000000001"
    owner_2 = "00000000-0000-0000-0000-000000000002"
    owner_timezones = {
        owner_1: "Asia/Hong_Kong",
        owner_2: "America/New_York",
    }
    seen: list[tuple[str, str | None, str | None, str | None]] = []
    seen_providers = []

    class CapturingProfileService:
        async def list_active_ledger_owner_ids(self) -> list[str]:
            return [owner_1, owner_2]

        async def get_timezone(self, owner_user_id: str) -> str:
            return owner_timezones[owner_user_id]

    class CapturingRepository:
        source = ""

        def __init__(
            self, *, market_data_provider, owner_user_id: str | None = None
        ) -> None:
            self.owner_user_id = owner_user_id
            seen_providers.append(market_data_provider)

        async def run_auto_post(self):
            seen.append(
                (
                    self.source,
                    self.owner_user_id,
                    get_ledger_owner_user_id(),
                    get_actor_timezone(),
                )
            )
            return {"posted_count": 1, "failure_count": 0}

    class CapturingSubscriptionRepository(CapturingRepository):
        source = "subscriptions"

    class CapturingInstallmentRepository(CapturingRepository):
        source = "installments"

    set_ledger_owner_user_id(None)
    monkeypatch.setattr(
        app_module.settings, "supabase_url", "https://project.supabase.co"
    )
    monkeypatch.setattr(app_module, "ProfileService", CapturingProfileService)
    monkeypatch.setattr(
        app_module,
        "LedgerSubscriptionRepository",
        CapturingSubscriptionRepository,
    )
    monkeypatch.setattr(
        app_module,
        "LedgerInstallmentRepository",
        CapturingInstallmentRepository,
    )

    result = await app_module._run_recurring_auto_post_once()

    assert seen == [
        ("subscriptions", owner_1, owner_1, "Asia/Hong_Kong"),
        ("installments", owner_1, owner_1, "Asia/Hong_Kong"),
        ("subscriptions", owner_2, owner_2, "America/New_York"),
        ("installments", owner_2, owner_2, "America/New_York"),
    ]
    assert len(seen_providers) == 4
    assert all(provider is market_data_provider for provider in seen_providers)
    assert result["posted_count"] == 4
    assert result["failure_count"] == 0
    assert result["owners_processed"] == 2
    assert get_ledger_owner_user_id() is None
    assert get_actor_timezone() is None


@pytest.mark.asyncio
async def test_recurring_auto_post_isolates_sources_for_the_same_owner(
    monkeypatch, market_data_provider,
) -> None:
    seen_providers = []
    log = Mock()
    monkeypatch.setattr(app_module, "logger", log)

    class FailingSubscriptionRepository:
        def __init__(self, *, market_data_provider, owner_user_id=None) -> None:
            assert owner_user_id is None
            seen_providers.append(market_data_provider)

        async def run_auto_post(self):
            raise RuntimeError("subscription probe failed")

    class CapturingInstallmentRepository:
        called = False

        def __init__(self, *, market_data_provider, owner_user_id=None) -> None:
            assert owner_user_id is None
            seen_providers.append(market_data_provider)

        async def run_auto_post(self):
            self.__class__.called = True
            return {"posted_count": 2, "failure_count": 0}

    monkeypatch.setattr(app_module.settings, "supabase_url", None)
    monkeypatch.setattr(
        app_module,
        "LedgerSubscriptionRepository",
        FailingSubscriptionRepository,
    )
    monkeypatch.setattr(
        app_module,
        "LedgerInstallmentRepository",
        CapturingInstallmentRepository,
    )

    result = await app_module._run_recurring_auto_post_once()

    assert seen_providers == [market_data_provider, market_data_provider]
    assert log.exception.call_args.args == ("recurring_auto_post_source_failed",)
    assert CapturingInstallmentRepository.called is True
    assert result["posted_count"] == 2
    assert result["failure_count"] == 1
    assert result["owners"][0]["sources"]["subscriptions"]["error"] == (
        "subscription probe failed"
    )


def test_manual_auto_post_http_routes_are_removed() -> None:
    subscription_paths = {
        route.path for route in app_module.subscriptions.router.routes
    }
    installment_paths = {route.path for route in app_module.installments.router.routes}

    assert "/auto-post/run" not in subscription_paths
    assert "/auto-post" not in installment_paths
