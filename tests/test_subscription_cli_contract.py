from __future__ import annotations

import inspect

from vestry.cli import subscriptions


def test_subscription_cli_create_update_use_versioned_schedule_options() -> None:
    source = inspect.getsource(subscriptions)
    create_parameters = inspect.signature(subscriptions.create_subscription).parameters
    update_parameters = inspect.signature(subscriptions.update_subscription).parameters

    assert "--effective-from" in source
    assert "--day-of-month" not in source
    assert "--expected-version" in source
    assert "--as-of" in source
    assert "--billing-anchor-date" not in source
    assert "--next-billing-date" not in source
    assert "effective_from" in create_parameters
    assert "day_of_month" not in create_parameters
    assert "next_billing_date" not in create_parameters
    assert "effective_from" in update_parameters
    assert "expected_version" in update_parameters
    assert "next_billing_date" not in update_parameters
