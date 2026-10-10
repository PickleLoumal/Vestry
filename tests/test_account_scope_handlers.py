from unittest.mock import AsyncMock

import pytest

from vestry.runtime.loop.execution import _account_scope_handlers

DEFAULT = "c239842c-0cd9-40b8-9b75-5b876593ea47"
EXPLICIT = "8975f5a8-c9c7-4a21-8944-7b910ec6eff7"


@pytest.mark.parametrize("account_id", [EXPLICIT, "invalid-id"])
@pytest.mark.parametrize("error_type", [ValueError, TypeError, AttributeError])
async def test_explicit_account_failure_is_not_retried_with_a_different_account(
    account_id, error_type
):
    failure = error_type("Original tool failure")
    handler = AsyncMock(side_effect=failure)
    wrapped = _account_scope_handlers(
        {"quant_account_snapshot": handler},
        request_metadata={"mentioned_account_ids": [DEFAULT]},
    )["quant_account_snapshot"]
    with pytest.raises(error_type) as caught:
        await wrapped({"account_id": account_id})
    assert caught.value is failure
    handler.assert_awaited_once_with({"account_id": account_id})


async def test_mention_supplies_only_an_omitted_account():
    handler = AsyncMock(return_value={"ok": True})
    wrapped = _account_scope_handlers(
        {"quant_account_snapshot": handler},
        request_metadata={"mentioned_account_ids": [DEFAULT]},
    )["quant_account_snapshot"]
    assert await wrapped({}) == {"ok": True}
    handler.assert_awaited_once_with({"account_id": DEFAULT})
