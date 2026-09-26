"""Subscription CLI commands for versioned recurring schedules."""

from __future__ import annotations

from vestry.market.engine import MarketDataEngine

from datetime import date
from decimal import Decimal
from typing import Any

import typer

from vestry.application.services.subscription_schedule_contract import (
    SubscriptionScheduleInput,
)
from vestry.cli._runner import (
    DATE_TYPE,
    echo_json,
    fail,
    parse_decimal,
    require_confirmation,
    run,
)
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

app = typer.Typer(help="Manage recurring subscriptions.")


def _repo(ledger_id: str | None) -> LedgerSubscriptionRepository:
    return LedgerSubscriptionRepository(ledger_id=ledger_id, market_data_provider=MarketDataEngine())


def _schedule(
    *,
    frequency: str,
    subscription_date: date,
    timezone: str,
) -> dict[str, Any]:
    payload = {
        key: value
        for key, value in {
            "frequency": frequency,
            "subscription_date": subscription_date,
            "timezone": timezone,
        }.items()
        if value is not None
    }
    return SubscriptionScheduleInput.model_validate(payload).model_dump(mode="python")


@app.command("list")
def list_subscriptions(
    as_of: date = typer.Option(..., "--as-of", click_type=DATE_TYPE),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
    active_only: bool = typer.Option(True, "--active-only/--all"),
) -> None:
    """List subscriptions at an explicit business date."""
    try:
        echo_json(run(_repo(ledger_id).list(as_of=as_of, active_only=active_only)))
    except Exception as exc:
        fail("Failed to list subscriptions.", details=str(exc))


@app.command("create")
def create_subscription(
    name: str = typer.Option(..., "--name"),
    amount: str = typer.Option(..., "--amount"),
    currency: str = typer.Option(..., "--currency"),
    account_id: str = typer.Option(..., "--account-id"),
    as_of: date = typer.Option(..., "--as-of", click_type=DATE_TYPE),
    frequency: str = typer.Option(..., "--frequency"),
    subscription_date: date | None = typer.Option(
        None, "--subscription-date", click_type=DATE_TYPE
    ),
    timezone: str = typer.Option(..., "--timezone"),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
    category_id: str | None = typer.Option(None, "--category-id"),
    auto_post: bool = typer.Option(False, "--auto-post/--no-auto-post"),
) -> None:
    """Create a subscription with one typed schedule revision."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")
    try:
        echo_json(
            run(
                _repo(ledger_id).create(
                    name=name,
                    amount=amount_decimal,
                    currency=currency,
                    schedule=_schedule(
                        frequency=frequency,
                        subscription_date=subscription_date or as_of,
                        timezone=timezone,
                    ),
                    category_id=category_id,
                    account_id=account_id,
                    as_of=as_of,
                    auto_post=auto_post,
                )
            )
        )
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to create subscription.", details=str(exc))


@app.command("update")
def update_subscription(
    subscription_id: str = typer.Argument(...),
    expected_version: int = typer.Option(..., "--expected-version"),
    as_of: date = typer.Option(..., "--as-of", click_type=DATE_TYPE),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
    name: str | None = typer.Option(None, "--name"),
    amount: str | None = typer.Option(None, "--amount"),
    currency: str | None = typer.Option(None, "--currency"),
    category_id: str | None = typer.Option(None, "--category-id"),
    account_id: str | None = typer.Option(None, "--account-id"),
    auto_post: bool | None = typer.Option(None, "--auto-post/--no-auto-post"),
    active: bool | None = typer.Option(None, "--active/--paused"),
    frequency: str | None = typer.Option(None, "--frequency"),
    subscription_date: date | None = typer.Option(
        None, "--subscription-date", click_type=DATE_TYPE
    ),
    timezone: str | None = typer.Option(None, "--timezone"),
) -> None:
    """Update metadata, subscription date and/or active state atomically."""
    amount_decimal = parse_decimal(amount, field_name="amount")
    patch = {
        key: value
        for key, value in {
            "name": name,
            "amount": amount_decimal,
            "currency": currency,
            "category_id": category_id,
            "account_id": account_id,
            "auto_post": auto_post,
        }.items()
        if value is not None
    }
    schedule_change = None
    if any(value is not None for value in (frequency, subscription_date, timezone)):
        current = run(_repo(ledger_id).get_by_id(subscription_id, as_of=as_of))
        if current is None:
            fail("Subscription not found.")
        saved = next(
            item
            for item in current["schedule_revisions"]
            if item["effective_until"] is None
        )
        schedule_change = _schedule(
            frequency=frequency or saved["frequency"],
            subscription_date=subscription_date
            or (
                as_of
                if active is True
                else date.fromisoformat(saved["subscription_date"])
            ),
            timezone=timezone or saved["timezone"],
        )
    if not patch and schedule_change is None and active is None:
        fail("No update fields provided.")
    try:
        updated = run(
            _repo(ledger_id).update(
                subscription_id,
                expected_version=expected_version,
                as_of=as_of,
                patch=patch,
                schedule_change=schedule_change,
                active=active,
            )
        )
        if updated is None:
            fail("Subscription not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update subscription.", details=str(exc))


@app.command("delete")
def delete_subscription(
    subscription_id: str = typer.Argument(...),
    expected_version: int = typer.Option(..., "--expected-version"),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    require_confirmation(yes=yes, action=f"Delete subscription {subscription_id}")
    deleted = run(
        _repo(ledger_id).delete(subscription_id, expected_version=expected_version)
    )
    if not deleted:
        fail("Subscription not found.")
    echo_json({"success": True, "message": "Subscription deleted."})
