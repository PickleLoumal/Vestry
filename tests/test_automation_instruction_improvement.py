from __future__ import annotations

from typing import Any

import pytest

from vestry.application.services.automation_instruction_improvement import (
    AutomationInstructionImprover,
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
