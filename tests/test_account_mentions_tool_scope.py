from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn


def _snapshot(handler):
    return compile_tool_execution_snapshot(
        ToolRegistry(
            (
                ToolDef(
                    name="quant_account_snapshot",
                    input_schema={
                        "type": "object",
                        "properties": {"account_id": {"type": "string"}},
                        "additionalProperties": False,
                    },
                    handler=handler,
                    display=ToolDisplaySpec(capability_kind="read"),
                ),
            )
        )
    )


@pytest.mark.asyncio
async def test_request_scoped_registry_defaults_account_snapshot_to_mentioned_account() -> (  # noqa: E501
    None
):
    calls: list[dict[str, object]] = []

    async def handler(arguments: dict[str, object]) -> dict[str, object]:
        calls.append(arguments)
        return {"ok": True, "account_id": arguments.get("account_id")}

    registry = _snapshot(handler)

    scoped = compile_tool_snapshot_for_turn(
        registry,
        request_metadata={"mentioned_account_ids": ["acc-1"]},
    )
    result = await scoped.handlers["quant_account_snapshot"]({})

    assert result == {"ok": True, "account_id": "acc-1"}
    assert calls == [{"account_id": "acc-1"}]


@pytest.mark.asyncio
async def test_turn_context_snapshot_metadata_scopes_mentioned_account() -> None:
    calls: list[dict[str, object]] = []

    async def handler(arguments: dict[str, object]) -> dict[str, object]:
        calls.append(arguments)
        return {"ok": True, "account_id": arguments.get("account_id")}

    registry = _snapshot(handler)
    turn_context = TurnContextSnapshot.from_chat_stream(
        run_id="run-mentions-1",
        query="Review @HSBC One",
        session_id="sess-mentions-1",
        provider="xai",
        provider_model="grok-test",
        actor="dev-token",
        mentions=[
            {
                "type": "account",
                "id": "acc-ctx-1",
                "label_snapshot": "HSBC One",
            }
        ],
    )

    scoped = compile_tool_snapshot_for_turn(
        registry,
        request_metadata=turn_context.to_metadata(),
    )
    result = await scoped.handlers["quant_account_snapshot"]({})

    assert result == {"ok": True, "account_id": "acc-ctx-1"}
    assert calls == [{"account_id": "acc-ctx-1"}]


@pytest.mark.asyncio
async def test_request_scoped_registry_overrides_invalid_account_display_name() -> None:
    calls: list[dict[str, object]] = []
    mentioned_account_id = "b86ccb5d-33a7-465f-b083-1ef53f016ab0"

    async def handler(arguments: dict[str, object]) -> dict[str, object]:
        calls.append(arguments)
        return {"ok": True, "account_id": arguments.get("account_id")}

    registry = _snapshot(handler)

    scoped = compile_tool_snapshot_for_turn(
        registry,
        request_metadata={"mentioned_account_ids": [mentioned_account_id]},
    )
    result = await scoped.handlers["quant_account_snapshot"](
        {"account_id": "汇财金卡(7486)"}
    )

    assert result == {"ok": True, "account_id": mentioned_account_id}
    assert calls == [{"account_id": mentioned_account_id}]


@pytest.mark.asyncio
async def test_quant_account_snapshot_returns_single_account_payload(
    monkeypatch,
) -> None:
    from vestry.agents.quant import tools as quant_tools

    class _Repo:
        async def get_account_preview(self, account_id: str):
            assert account_id == "acc-1"
            return {
                "account": {
                    "id": "acc-1",
                    "name": "HSBC One",
                    "type": "asset",
                    "currency_code": "HKD",
                    "current_balance": 64970.67,
                    "account_role": "asset",
                    "include_net_worth": True,
                    "notes": None,
                    "card_network": "generic",
                    "credit_card": None,
                    "last_activity_date": date(2026, 4, 30),
                },
                "recent_transactions": [
                    {
                        "id": "tx-1",
                        "transaction_type": "income",
                        "amount": 100.0,
                        "currency": "HKD",
                        "transaction_date": "2026-04-30",
                        "description": "Salary",
                    }
                ],
            }

    monkeypatch.setattr(
        quant_tools,
        "LedgerAccountRepository",
        lambda **_kwargs: _Repo(),
    )

    result = await quant_tools.quant_account_snapshot_impl(
        agent=SimpleNamespace(
            sql_repo=SimpleNamespace(
                resolved_ledger_id=AsyncMock(return_value="ledger-test")
            )
        ),
        account_id="acc-1",
    )

    assert result["account"]["id"] == "acc-1"
    assert result["account"]["current_balance"] == 64970.67
    assert result["account"]["last_activity_date"] == "2026-04-30"
    assert result["health"]["status"] == "healthy"
    assert result["summary_text"] == "The selected account snapshot was retrieved."
    assert set(result) == {"account", "health", "summary_text"}
