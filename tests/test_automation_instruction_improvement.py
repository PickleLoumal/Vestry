from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.responses import assistant_message_events
from vestry.application.services.automation_instruction_improvement import (
    AutomationInstructionImprover,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
)
from vestry.runtime.providers.base import ProviderRegistry


class _InstructionClient:
    enabled = True

    def __init__(self, output: str, *, status: str | None = None) -> None:
        self.output = output
        self.status = status
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> dict[str, str]:
        self.requests.append(kwargs)
        response = {"output_text": self.output}
        if self.status is not None:
            response["status"] = self.status
        return response

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


@pytest.mark.asyncio
@pytest.mark.parametrize("response_status", [None, "completed"])
async def test_improver_uses_selected_model_context_and_returns_instruction_only(
    response_status: str | None,
) -> None:
    client = _InstructionClient(
        "Review weekly cash flow, flag material budget variances, and return "
        "a concise action summary.",
        status=response_status,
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
                for event in assistant_message_events(
                    "Review weekly cash flow and ",
                    "flag material budget variances.",
                    item_id="gemini-message-1",
                    phase=None,
                    output_index=0,
                ):
                    yield event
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

    assert improved == ("Review weekly cash flow and flag material budget variances.")
    assert client.requests[0]["stream"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["incomplete", "failed", "cancelled"])
@pytest.mark.parametrize("typed_response", [False, True])
async def test_improver_rejects_partial_non_streaming_instruction(
    status: str, typed_response: bool
) -> None:
    class _PartialInstructionClient(_InstructionClient):
        async def create(self, **kwargs: Any) -> Any:
            self.requests.append(kwargs)
            payload = {"status": status, "output_text": "Review all accounts."}
            return SimpleNamespace(**payload) if typed_response else payload

    client = _PartialInstructionClient("")
    service = AutomationInstructionImprover(
        provider_registry=ProviderRegistry(xai_factory=lambda: client)
    )

    with pytest.raises(RuntimeError, match="did not complete"):
        await service.improve(
            instruction="Review all accounts, but exclude closed accounts.",
            model_mode="fast",
        )
    assert len(client.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal", ["missing", "incomplete", "length"])
async def test_improver_rejects_partial_streaming_instruction(terminal: str) -> None:
    class _PartialStreamingClient(_InstructionClient):
        async def create(self, **kwargs: Any) -> Any:
            self.requests.append(kwargs)

            async def events() -> Any:
                for event in assistant_message_events("Review all accounts."):
                    yield event
                if terminal != "missing":
                    yield ResponseCompleted(
                        response_id="partial-response",
                        usage={},
                        terminal_status=(
                            "incomplete" if terminal == "incomplete" else "completed"
                        ),
                        finish_reason="length" if terminal == "length" else None,
                    )

            return events()

    client = _PartialStreamingClient("")
    service = AutomationInstructionImprover(
        provider_registry=ProviderRegistry(gemini_factory=lambda: client)
    )

    with pytest.raises(RuntimeError, match="did not complete"):
        await service.improve(
            instruction="Review all accounts, but exclude closed accounts.",
            model_mode="gemini-thinking",
        )
    assert len(client.requests) == 1
