from __future__ import annotations

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
)
from tests.support.vql_commands import patch_command_dependency


def _final_identity(response_id: str) -> dict[str, object]:
    return {
        "response_id": response_id,
        "item_id": f"{response_id}:message",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


def _resolved_provider():
    from vestry.runtime.providers.contracts import (
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    return ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=object(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )


def _turn_context():
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.event_stream import RunEventEmitter
    from vestry.runtime.loop.models import TurnExecutionContext, TurnRequest
    from vestry.runtime.providers.contracts import ProviderName

    request = TurnRequest(
        run_id="run_bookkeeping_schema",
        query="帮我记一笔账: 四月二号 Golflab",
        provider=ProviderName.XAI,
        session_id="session-bookkeeping-schema",
        metadata={"actor": "user-1", "user_id": "user-1"},
    )
    return TurnExecutionContext(
        tool_pool_request=TurnContextSnapshot.from_turn_request(
            request
        ).tool_pool_request(),
        request=request,
        provider=_resolved_provider(),
        emitter=RunEventEmitter(run_id=request.run_id),
    )


@pytest.mark.asyncio
async def test_agent_turn_executor_has_no_ledger_inventory_prompt_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    captured_prompt_kwargs: dict[str, object] = {}

    class _FakeModelToolLoop(ModelToolLoop):
        async def run(self, **kwargs):
            del kwargs
            yield RuntimeTextDelta(text="Ready.")
            yield RuntimeCompleted(
                response_id="resp_bookkeeping_schema_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
                final_response_identity=_final_identity("resp_bookkeeping_schema_1"),
            )

    def _prompt_builder(**kwargs):
        captured_prompt_kwargs.update(kwargs)
        return "Prompt."

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop", _FakeModelToolLoop
    )
    service = AgentTurnExecutor(
        tool_registry=compile_tool_execution_snapshot(ToolRegistry(())),
        system_prompt_builder=_prompt_builder,
    )
    await service(_turn_context())
    assert "account_schema" not in captured_prompt_kwargs


@pytest.mark.asyncio
async def test_propose_transaction_resolves_labels_to_canonical_ids_before_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Repo:
        async def get_account_identities(self) -> list[dict[str, object]]:
            return [
                {"id": "8a6d7f20-8f58-4fbd-9af8-46f6cf5ff111", "name": "汇丰One(3197)"}
            ]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "0bd4fc37-16ae-4d37-b7d9-d54cd86cb222",
                    "name": "运动与健身",
                    "full_path": "身体 / 运动与健身",
                    "type": "expense",
                }
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    patch_command_dependency(monkeypatch, "_assert_account_exists", _noop)
    patch_command_dependency(monkeypatch, "_assert_category_exists", _noop)
    patch_command_dependency(
        monkeypatch,
        "LedgerTransactionRepository",
        lambda **_kwargs: _Repo(),
    )
    from vestry.application.services.ledger_commands.context import (
        CommandRequestContext,
    )
    from vestry.application.services.ledger_commands.service import LedgerCommandService

    prepared = await LedgerCommandService(
        CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).prepare(
        {
            "domain": "transaction",
            "action": "insert",
            "parameters": {
                "rows": [
                    {
                        "type": "expense",
                        "amount": 1900.0,
                        "currency": "HKD",
                        "description": "Golflab 高尔夫",
                        "date": "2026-04-01",
                        "source_account_id": "汇丰One(3197)",
                        "category_id": "身体 / 运动与健身",
                        "tags": ["Daily Expenses"],
                    }
                ]
            },
        },
        context=CommandRequestContext("sess-1", "dev-token"),
    )
    payload = dict(prepared.entries[0]["payload"])
    idempotency_key = payload.pop("idempotency_key")
    assert idempotency_key.startswith("proposal:transaction:")
    assert payload == {
        "type": "expense",
        "amount": "1900",
        "currency": "HKD",
        "description": "Golflab 高尔夫",
        "date": "2026-04-01",
        "source_account_id": "8a6d7f20-8f58-4fbd-9af8-46f6cf5ff111",
        "category_id": "0bd4fc37-16ae-4d37-b7d9-d54cd86cb222",
        "tags": ["Daily Expenses"],
    }
