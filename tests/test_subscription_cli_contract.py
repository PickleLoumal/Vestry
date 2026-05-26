from __future__ import annotations

import inspect

from vestry.cli import subscriptions


def test_subscription_cli_create_update_use_billing_anchor_date_option() -> None:
    source = inspect.getsource(subscriptions)
    create_parameters = inspect.signature(subscriptions.create_subscription).parameters
    update_parameters = inspect.signature(subscriptions.update_subscription).parameters

    assert "--billing-anchor-date" in source
    assert "--next-billing-date" not in source
    assert "billing_anchor_date" in create_parameters
    assert "next_billing_date" not in create_parameters
    assert "billing_anchor_date" in update_parameters
    assert "next_billing_date" not in update_parameters
