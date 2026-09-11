from __future__ import annotations

import inspect

from vestry.cli import subscriptions


def test_subscription_cli_create_update_use_versioned_schedule_options() -> None:
    source = inspect.getsource(subscriptions)
    create_parameters = inspect.signature(subscriptions.create_subscription).parameters
    update_parameters = inspect.signature(subscriptions.update_subscription).parameters

    assert "--subscription-date" in source
    assert "--day-of-month" not in source
    assert "--expected-version" in source
    assert "--as-of" in source
    assert "--billing-anchor-date" not in source
    assert "--next-billing-date" not in source
    assert "subscription_date" in create_parameters
    assert "day_of_month" not in create_parameters
    assert "next_billing_date" not in create_parameters
    assert "subscription_date" in update_parameters
    assert "expected_version" in update_parameters
    assert "next_billing_date" not in update_parameters


def test_cli_defaults_creation_date_and_keeps_explicit_date_on_compound_resume(
    monkeypatch,
):
    import asyncio
    from datetime import date

    from typer.testing import CliRunner

    calls = []

    class Repository:
        async def create(self, **kwargs):
            calls.append(kwargs)
            return {"id": "synthetic"}

        async def get_by_id(self, subscription_id, *, as_of):
            assert subscription_id == "synthetic"
            assert as_of == date(2026, 9, 9)
            return {
                "schedule_revisions": [
                    {
                        "frequency": "monthly",
                        "subscription_date": "2026-07-29",
                        "timezone": "Asia/Hong_Kong",
                        "effective_until": None,
                    }
                ]
            }

        async def update(self, subscription_id, **kwargs):
            calls.append(kwargs)
            return {"id": subscription_id}

    monkeypatch.setattr(subscriptions, "_repo", lambda _ledger_id: Repository())
    monkeypatch.setattr(subscriptions, "run", asyncio.run)
    runner = CliRunner()
    for chosen in (None, "2026-09-08", "2026-09-10"):
        args = [
            "create",
            "--name",
            "railway",
            "--amount",
            "5",
            "--currency",
            "USD",
            "--account-id",
            "synthetic",
            "--as-of",
            "2026-09-09",
            "--frequency",
            "monthly",
            "--timezone",
            "Asia/Hong_Kong",
        ]
        if chosen:
            args += ["--subscription-date", chosen]
        result = runner.invoke(subscriptions.app, args)
        assert result.exit_code == 0, result.output
        assert calls[-1]["schedule"]["subscription_date"] == date.fromisoformat(
            chosen or "2026-09-09"
        )
    result = runner.invoke(
        subscriptions.app,
        [
            "update",
            "synthetic",
            "--expected-version",
            "7",
            "--as-of",
            "2026-09-09",
            "--subscription-date",
            "2026-09-08",
            "--active",
        ],
    )
    assert result.exit_code == 0, result.output
    assert calls[-1]["active"] is True
    assert calls[-1]["schedule_change"] == {
        "frequency": "monthly",
        "subscription_date": date(2026, 9, 8),
        "timezone": "Asia/Hong_Kong",
    }
