from __future__ import annotations

from typing import Any

import pytest
import typer

from vestry.cli import budgets


def test_budget_cli_create_rejects_non_month_period_before_repo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _fail_if_called(_coro: Any) -> Any:
        pytest.fail(
            "budget create should reject non-month periods before repository use"
        )

    monkeypatch.setattr(budgets, "run", _fail_if_called)

    with pytest.raises(typer.Exit) as exc_info:
        budgets.create_budget(
            period_type="year",
            period_value="2026",
            amount="1000",
            ledger_id=None,
            currency="HKD",
            category_id=None,
        )

    assert exc_info.value.exit_code == 1
    assert "Period type must be one of: month." in capsys.readouterr().err


def test_budget_cli_compare_accepts_repository_supported_quarter_period(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class _Repo:
        def get_budget_vs_spending(self, **kwargs: Any) -> object:
            captured.update(kwargs)
            return object()

    monkeypatch.setattr(budgets, "_repo", lambda _ledger_id: _Repo())
    monkeypatch.setattr(
        budgets,
        "run",
        lambda _coro: {
            "period_type": "quarter",
            "period_value": "2026-Q1",
            "items": [],
        },
    )

    budgets.compare_budget(
        period_type="quarter",
        period_value="2026-Q1",
        ledger_id=None,
    )

    assert captured["period_type"] == "quarter"
    assert captured["period_value"] == "2026-Q1"
