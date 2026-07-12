from __future__ import annotations

import pytest

from vestry.ledger import reconcile


@pytest.mark.asyncio
async def test_explicit_empty_targets_do_not_use_cookie_defaults(monkeypatch) -> None:
    def fail_session_scope():
        raise AssertionError("empty reconciliation must not access the database")

    monkeypatch.setattr(reconcile, "session_scope", fail_session_scope)

    result = await reconcile.reconcile_opening_balances({})

    assert result == {"updated": [], "errors": []}
