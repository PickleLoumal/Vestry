from __future__ import annotations

import json
from decimal import Decimal

import pytest

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.evaluation import (
    ShadowEvaluationInput,
    build_semantic_check_requests,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.semantic_checker import LLMSemanticChecker


class _FakeClient:
    enabled = True

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "output_text": json.dumps(
                {
                    "relation": "supports",
                    "confidence": "0.97",
                    "evidence_necessity": [
                        {
                            "evidence_id": kwargs["metadata"]["evidence_id"],
                            "necessity": "necessary",
                            "confidence": "0.95",
                        }
                    ],
                    "explanation": "The exact ledger value supports the claim.",
                }
            )
        }


@pytest.mark.asyncio
async def test_llm_semantic_checker_returns_typed_edge_judgment() -> None:
    run = AttributionRun.open(run_id="run-semantic", session_id="session-semantic")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="accounts/a/balance",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Balance is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    request = build_semantic_check_requests(
        ShadowEvaluationInput(graph=answer.attribution)
    )[0]
    client = _FakeClient()
    checker = LLMSemanticChecker(
        client_resolver=lambda: (client, "judge-model"),
        enabled_resolver=lambda: True,
        response_text_extractor=lambda response: response["output_text"],
    )

    result = await checker.check(request)

    assert checker.enabled() is True
    assert result.check_id == request.check_id
    assert result.edge_id == request.edge.edge_id
    assert result.relation == "supports"
    assert result.confidence == Decimal("0.97")
    assert result.evidence_necessity[0].evidence_id == handle.evidence_id
    assert client.calls[0]["model"] == "judge-model"
    assert client.calls[0]["metadata"]["usage_scenario"] == "attribution_evaluator"
    assert "max_output_tokens" not in client.calls[0]


def test_llm_semantic_checker_exposes_dynamic_enablement() -> None:
    checker = LLMSemanticChecker(
        client_resolver=lambda: (_FakeClient(), "judge-model"),
        enabled_resolver=lambda: False,
        response_text_extractor=lambda response: response["output_text"],
    )

    assert checker.enabled() is False
