"""
Subscription CLI commands.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import typer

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

_VALID_FREQUENCIES = {"weekly", "monthly", "quarterly", "yearly"}


def _repo(ledger_id: str | None) -> LedgerSubscriptionRepository:
    return LedgerSubscriptionRepository(ledger_id=ledger_id)


def _normalize_frequency(frequency: str) -> str:
    normalized = frequency.lower().strip()
    if normalized not in _VALID_FREQUENCIES:
        fail("Frequency must be one of: weekly, monthly, quarterly, yearly.")
    return normalized


@app.command("list")
def list_subscriptions(
    ledger_id: str | None = typer.Option(
        None,
        "--ledger-id",
        help="Optional ledger ID.",
    ),
    active_only: bool = typer.Option(
        True,
        "--active-only/--all",
        help="List only active subscriptions by default.",
    ),
) -> None:
    """List subscriptions."""
    try:
        echo_json(run(_repo(ledger_id).list(active_only=active_only)))
    except Exception as exc:
        fail("Failed to list subscriptions.", details=str(exc))


@app.command("create")
def create_subscription(
    name: str = typer.Option(..., "--name", help="Subscription name."),
    amount: str = typer.Option(..., "--amount", help="Recurring amount."),
    account_id: str = typer.Option(..., "--account-id", help="Posting account ID."),
    billing_anchor_date: date = typer.Option(
        ...,
        "--billing-anchor-date",
        click_type=DATE_TYPE,
        help="Billing anchor date (YYYY-MM-DD).",
    ),
    ledger_id: str | None = typer.Option(
        None,
        "--ledger-id",
        help="Optional ledger ID.",
    ),
    currency: str = typer.Option("HKD", "--currency", help="Currency code."),
    frequency: str = typer.Option(
        "monthly", "--frequency", help="weekly|monthly|quarterly|yearly."
    ),
    category_id: str | None = typer.Option(
        None, "--category-id", help="Optional category ID."
    ),
    auto_post: bool = typer.Option(
        False,
        "--auto-post/--no-auto-post",
        help="Enable or disable auto-posting.",
    ),
    active: bool = typer.Option(
        True,
        "--active/--inactive",
        help="Mark subscription as active or inactive.",
    ),
) -> None:
    """Create a subscription."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    try:
        created = run(
            _repo(ledger_id).create(
                name=name,
                amount=amount_decimal,
                currency=currency,
                frequency=_normalize_frequency(frequency),
                billing_anchor_date=billing_anchor_date,
                category_id=category_id,
                account_id=account_id,
                auto_post=auto_post,
                active=active,
            )
        )
        echo_json(created)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to create subscription.", details=str(exc))


@app.command("update")
def update_subscription(
    subscription_id: str = typer.Argument(..., help="Subscription ID."),
    ledger_id: str | None = typer.Option(
        None,
        "--ledger-id",
        help="Optional ledger ID.",
    ),
    name: str | None = typer.Option(None, "--name", help="Updated name."),
    amount: str | None = typer.Option(None, "--amount", help="Updated amount."),
    currency: str | None = typer.Option(None, "--currency", help="Updated currency."),
    frequency: str | None = typer.Option(
        None, "--frequency", help="Updated frequency: weekly|monthly|quarterly|yearly."
    ),
    billing_anchor_date: date | None = typer.Option(
        None,
        "--billing-anchor-date",
        click_type=DATE_TYPE,
        help="Updated billing anchor date.",
    ),
    category_id: str | None = typer.Option(
        None, "--category-id", help="Updated category ID."
    ),
    account_id: str | None = typer.Option(
        None, "--account-id", help="Updated account ID."
    ),
    auto_post: bool | None = typer.Option(
        None,
        "--auto-post/--no-auto-post",
        help="Enable/disable auto-posting.",
    ),
    active: bool | None = typer.Option(
        None,
        "--active/--inactive",
        help="Enable/disable subscription.",
    ),
) -> None:
    """Update subscription fields."""
    amount_decimal = parse_decimal(amount, field_name="amount")
    if amount_decimal is not None and amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    normalized_frequency: str | None = None
    if frequency is not None:
        normalized_frequency = _normalize_frequency(frequency)

    if (
        name is None
        and amount_decimal is None
        and currency is None
        and normalized_frequency is None
        and billing_anchor_date is None
        and category_id is None
        and account_id is None
        and auto_post is None
        and active is None
    ):
        fail("No update fields provided.")

    try:
        updated = run(
            _repo(ledger_id).update(
                subscription_id,
                name=name,
                amount=amount_decimal,
                currency=currency,
                frequency=normalized_frequency,
                billing_anchor_date=billing_anchor_date,
                category_id=category_id,
                account_id=account_id,
                auto_post=auto_post,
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
    subscription_id: str = typer.Argument(..., help="Subscription ID."),
    ledger_id: str | None = typer.Option(
        None,
        "--ledger-id",
        help="Optional ledger ID.",
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete a subscription."""
    require_confirmation(yes=yes, action=f"Delete subscription {subscription_id}")

    try:
        deleted = run(_repo(ledger_id).delete(subscription_id))
        if not deleted:
            fail("Subscription not found.")
        echo_json({"success": True, "message": "Subscription deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete subscription.", details=str(exc))


@app.command("auto-post")
def auto_post_subscriptions(
    ledger_id: str | None = typer.Option(
        None,
        "--ledger-id",
        help="Optional ledger ID.",
    ),
    as_of: date | None = typer.Option(
        None,
        "--as-of",
        click_type=DATE_TYPE,
        help="Post due subscriptions up to this date.",
    ),
) -> None:
    """Run subscription auto-posting."""
    try:
        echo_json(run(_repo(ledger_id).run_auto_post(as_of=as_of)))
    except Exception as exc:
        fail("Failed to run subscription auto-post.", details=str(exc))
