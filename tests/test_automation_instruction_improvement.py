from __future__ import annotations

from typing import Any

import pytest

from vestry.application.services.automation_instruction_improvement import (
    AutomationInstructionImprover,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseCompleted,
)
from vestry.runtime.providers.base import ProviderRegistry


class _InstructionClient:
    enabled = True

    def __init__(self, output: str) -> None:
        self.output = output
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> dict[str, str]:
        self.requests.append(kwargs)
        return {"output_text": self.output}

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


@pytest.mark.asyncio
async def test_improver_uses_selected_model_context_and_returns_instruction_only(
) -> None:
    client = _InstructionClient(
        "Review weekly cash flow, flag material budget variances, and return "
        "a concise action summary."
    )
    service = AutomationInstructionImprover(
        provider_registry=ProviderRegistry(xai_factory=lambda: client)
    )

    improved = await service.improve(
        instruction="Review my weekly spending.",
        model_mode="fast",
        capability_context=["Ledger access: Read current-user ledger data."],
        skill_context=["budget review"],
        forbidden_capability_names=["ledger_read"],
    )

    assert improved == (
        "Review weekly cash flow, flag material budget variances, and return "
        "a concise action summary."
    )
    request = client.requests[0]
    assert request["model"] == "grok-4.3-latest"
    assert "Read current-user ledger data." in request["input"][1]["content"]
    assert request["stream"] is False


@pytest.mark.asyncio
async def test_improver_consumes_canonical_streaming_assistant_deltas() -> None:
    class _StreamingInstructionClient(_InstructionClient):
        async def create(self, **kwargs: Any) -> Any:
            self.requests.append(kwargs)

            async def events() -> Any:
                yield ResponseAssistantMessageDelta(
                    item_id="gemini-message-1",
                    phase=None,
                    text="Review weekly cash flow and ",
                    output_index=0,
                )
                yield ResponseAssistantMessageDelta(
                    item_id="gemini-message-1",
                    phase=None,
                    text="flag material budget variances.",
                    output_index=0,
                )
                yield ResponseCompleted(
                    response_id="gemini-response-1",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                )

            return events()

    client = _StreamingInstructionClient("")
    service = AutomationInstructionImprover(
        provider_registry=ProviderRegistry(gemini_factory=lambda: client)
    )

    improved = await service.improve(
        instruction="Review my spending.",
        model_mode="gemini-thinking",
    )

    assert improved == (
        "Review weekly cash flow and flag material budget variances."
    )
    assert client.requests[0]["stream"] is True
