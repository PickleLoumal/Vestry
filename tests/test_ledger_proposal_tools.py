from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_create_all_tools_registers_proposal_tools_and_creates_transaction_proposal(monkeypatch) -> None:
    from vestry.application.services.proposals import ProposalRecord
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.orchestrator.tools import create_all_tools

    class _ProposalService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def create_proposal(
            self,
            *,
            session_id: str,
            actor: str,
            action_type: str,
            payload: dict[str, object],
            impact_snapshot: dict[str, object] | None,
            summary: str,
            details: dict[str, object] | None,
        ) -> ProposalRecord:
            self.calls.append(
                {
                    "session_id": session_id,
                    "actor": actor,
                    "action_type": action_type,
                    "payload": payload,
                    "impact_snapshot": impact_snapshot,
                    "summary": summary,
                    "details": details,
                }
            )
            return ProposalRecord(
                proposal_id="prop_123",
                session_id=session_id,
                actor=actor,
                action_type=action_type,
                summary=summary,
                details=details or {},
                impact_snapshot=impact_snapshot or {},
                payload=payload,
                status="pending",
                created_at=datetime(2026, 3, 26, 12, 0, tzinfo=timezone.utc),
            )

    proposal_service = _ProposalService()

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    tool_names = {tool["name"] for tool in registry.tools if tool.get("type") == "function"}
    assert {
        "propose_transaction",
        "propose_budget",
        "propose_subscription",
        "propose_installment",
        "propose_savings_transfer",
    }.issubset(tool_names)

    result = await registry.custom_tool_handlers["propose_transaction"](
        {
            "type": "expense",
            "amount": 88.2,
            "currency": "HKD",
            "description": "Tokyo hotel",
            "date": "2026-03-26",
            "source_account_id": "acct_hkd",
            "category_id": "category-travel",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    assert proposal_service.calls == [
        {
            "session_id": "sess-1",
            "actor": "dev-token",
            "action_type": "create_transaction",
            "payload": {
                "type": "expense",
                "amount": 88.2,
                "currency": "HKD",
                "description": "Tokyo hotel",
                "date": "2026-03-26",
                "source_account_id": "acct_hkd",
                "category_id": "category-travel",
            },
            "impact_snapshot": {},
            "summary": "Create transaction proposal",
            "details": {
                "description": "Tokyo hotel",
                "currency": "HKD",
            },
        }
    ]
    assert result["proposal"]["proposal_id"] == "prop_123"
    assert result["proposal"]["action_type"] == "create_transaction"
    assert result["summary"] == "Create transaction proposal"
