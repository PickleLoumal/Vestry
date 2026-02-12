"""
Unit tests for Guardian quant-tool integration after MCP removal.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.agents.guardian.agent import GuardianAgent
from vestry.agents.guardian.verification import GroundTruthEntry


class _FakeLLM:
    def __init__(self, *, enabled: bool, response: str = '{"formulas": []}') -> None:
        self.enabled = enabled
        self._response = response

    async def chat(self, **_kwargs):
        return self._response


def test_get_quant_tool_docs_only_includes_relevant_tools():
    guardian = GuardianAgent(
        llm_client=_FakeLLM(enabled=False),
        quant_tools=[
            SimpleNamespace(name="quant_eval_formula", description="Evaluate formulas"),
            SimpleNamespace(name="valuation_debt_score", description="Debt scoring"),
            SimpleNamespace(name="irrelevant_tool", description="Should not appear"),
        ],
    )

    docs = guardian._get_quant_tool_docs()
    assert "quant_eval_formula" in docs
    assert "valuation_debt_score" in docs
    assert "irrelevant_tool" not in docs


@pytest.mark.asyncio
async def test_secondary_verify_returns_empty_without_injected_dependencies():
    guardian = GuardianAgent(
        llm_client=_FakeLLM(enabled=True),
        eval_formula_impl=None,
        quant_agent=None,
        quant_tools=[],
    )

    claims = await guardian._secondary_verify(
        unconfirmed=[{"text": "5.5%", "label": "Debt ratio", "value": 5.5, "unit": "%"}],
        registry=[
            GroundTruthEntry(
                label="Net Worth",
                value=100000,
                display_value="HKD 100,000",
                source="quant",
                unit="HKD",
            )
        ],
        references=None,
    )

    assert claims == []


@pytest.mark.asyncio
async def test_secondary_verify_uses_llm_formulas_and_quant_eval_impl():
    llm_response = json.dumps(
        {
            "formulas": [
                {
                    "index": 0,
                    "formula": "total_liabilities / net_worth * 100",
                    "expected": 5.5,
                    "label": "debt ratio",
                }
            ]
        }
    )
    eval_formula_impl = AsyncMock(
        return_value={
            "results": [
                {
                    "ok": True,
                    "computed": 5.4,
                    "formula": "total_liabilities / net_worth * 100",
                    "match": True,
                    "rel_error": 0.01,
                }
            ]
        }
    )

    guardian = GuardianAgent(
        llm_client=_FakeLLM(enabled=True, response=llm_response),
        eval_formula_impl=eval_formula_impl,
        quant_agent=SimpleNamespace(name="quant-agent"),
        quant_tools=[SimpleNamespace(name="quant_eval_formula", description="Evaluate")],
    )

    claims = await guardian._secondary_verify(
        unconfirmed=[{"text": "5.5%", "label": "Debt Ratio", "value": 5.5, "unit": "%"}],
        registry=[
            GroundTruthEntry(
                label="Net Worth",
                value=100000,
                display_value="HKD 100,000",
                source="quant",
                unit="HKD",
            ),
            GroundTruthEntry(
                label="Total Liabilities",
                value=5500,
                display_value="HKD 5,500",
                source="quant",
                unit="HKD",
            ),
        ],
        references=None,
    )

    eval_formula_impl.assert_awaited_once()
    assert len(claims) == 1
    assert claims[0].source == "quant"
    assert claims[0].match_type in {"exact", "corrected"}
