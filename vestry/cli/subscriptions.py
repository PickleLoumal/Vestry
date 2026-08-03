"""Subscription CLI commands for versioned recurring schedules."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import typer
from pydantic import TypeAdapter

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
_SCHEDULE_ADAPTER = TypeAdapter(SubscriptionScheduleInput)


def _repo(ledger_id: str | None) -> LedgerSubscriptionRepository:
    return LedgerSubscriptionRepository(ledger_id=ledger_id)


def _schedule(
    *,
    frequency: str,
    effective_from: date,
    timezone: str,
    weekday: int | None,
    day_mode: str | None,
    day_of_month: int | None,
    month_of_year: int | None,
    quarter_phase_month: int | None,
) -> dict[str, Any]:
    payload = {
        key: value
        for key, value in {
            "frequency": frequency,
            "effective_from": effective_from,
            "timezone": timezone,
            "weekday": weekday,
            "day_mode": day_mode,
            "day_of_month": day_of_month,
            "month_of_year": month_of_year,
            "quarter_phase_month": quarter_phase_month,
        }.items()
        if value is not None
    }
    return _SCHEDULE_ADAPTER.validate_python(payload).model_dump(mode="python")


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
    effective_from: date = typer.Option(..., "--effective-from", click_type=DATE_TYPE),
    timezone: str = typer.Option(..., "--timezone"),
    weekday: int | None = typer.Option(None, "--weekday"),
    day_mode: str | None = typer.Option(None, "--day-mode"),
    day_of_month: int | None = typer.Option(None, "--day-of-month"),
    month_of_year: int | None = typer.Option(None, "--month-of-year"),
    quarter_phase_month: int | None = typer.Option(None, "--quarter-phase-month"),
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
                        effective_from=effective_from,
                        timezone=timezone,
                        weekday=weekday,
                        day_mode=day_mode,
                        day_of_month=day_of_month,
                        month_of_year=month_of_year,
                        quarter_phase_month=quarter_phase_month,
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
    schedule_frequency: str | None = typer.Option(None, "--schedule-frequency"),
    effective_from: date | None = typer.Option(
        None, "--effective-from", click_type=DATE_TYPE
    ),
    timezone: str | None = typer.Option(None, "--timezone"),
    weekday: int | None = typer.Option(None, "--weekday"),
    day_mode: str | None = typer.Option(None, "--day-mode"),
    day_of_month: int | None = typer.Option(None, "--day-of-month"),
    month_of_year: int | None = typer.Option(None, "--month-of-year"),
    quarter_phase_month: int | None = typer.Option(None, "--quarter-phase-month"),
) -> None:
    """Update metadata and/or replace the schedule from an effective date."""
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
    if schedule_frequency is not None:
        if effective_from is None or timezone is None:
            fail("--effective-from and --timezone are required for a schedule change.")
        schedule_change = _schedule(
            frequency=schedule_frequency,
            effective_from=effective_from,
            timezone=timezone,
            weekday=weekday,
            day_mode=day_mode,
            day_of_month=day_of_month,
            month_of_year=month_of_year,
            quarter_phase_month=quarter_phase_month,
        )
    if not patch and schedule_change is None:
        fail("No update fields provided.")
    try:
        updated = run(
            _repo(ledger_id).update(
                subscription_id,
                expected_version=expected_version,
                as_of=as_of,
                patch=patch,
                schedule_change=schedule_change,
            )
        )
        if updated is None:
            fail("Subscription not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update subscription.", details=str(exc))


@app.command("pause")
def pause_subscription(
    subscription_id: str = typer.Argument(...),
    expected_version: int = typer.Option(..., "--expected-version"),
    as_of: date = typer.Option(..., "--as-of", click_type=DATE_TYPE),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
) -> None:
    echo_json(
        run(
            _repo(ledger_id).pause(
                subscription_id, expected_version=expected_version, as_of=as_of
            )
        )
    )


@app.command("resume")
def resume_subscription(
    subscription_id: str = typer.Argument(...),
    expected_version: int = typer.Option(..., "--expected-version"),
    as_of: date = typer.Option(..., "--as-of", click_type=DATE_TYPE),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
) -> None:
    echo_json(
        run(
            _repo(ledger_id).resume(
                subscription_id, expected_version=expected_version, as_of=as_of
            )
        )
    )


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


@app.command("auto-post")
def auto_post_subscriptions(
    as_of: date = typer.Option(..., "--as-of", click_type=DATE_TYPE),
    ledger_id: str | None = typer.Option(None, "--ledger-id"),
) -> None:
    """Run subscription auto-posting through an explicit business date."""
    try:
        echo_json(run(_repo(ledger_id).run_auto_post(as_of=as_of)))
    except Exception as exc:
        fail("Failed to run subscription auto-post.", details=str(exc))
