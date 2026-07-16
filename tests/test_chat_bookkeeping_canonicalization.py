from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest


def _resolved_provider():
    from vestry.orchestrator.langgraph.types import (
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


def _graph_context():
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderName,
    )

    request = GraphRunRequest(
        run_id="run_bookkeeping_schema",
        query="帮我记一笔账: 四月二号 Golflab",
        provider=ProviderName.XAI,
    )
    return GraphNodeContext(
        request=request,
        provider=_resolved_provider(),
        phase=GraphPhase.SYNTHESIS,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.SYNTHESIS,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.PLANNING, GraphPhase.SYNTHESIS),
        events=(),
        context={},
        provenance=(),
        evidence=(),
        artifacts=(),
        answer_chunks=(),
        final_answer=None,
        usage=None,
        output=None,
        error=None,
    )


@pytest.mark.asyncio
async def test_synthesis_node_service_injects_bookkeeping_schema_into_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.orchestrator.tools import ResponseToolRegistry

    captured_prompt_kwargs: dict[str, object] = {}

    class _FakeResponsesAgentLoop:
        def __init__(
            self,
            *,
            client,
            custom_tool_handlers,
            tool_registry=None,
            **kwargs,
        ):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeTextDelta(text="Ready.")
            yield RuntimeCompleted(
                response_id="resp_bookkeeping_schema_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    async def _bookkeeping_schema_provider() -> list[str]:
        return [
            "Account: 汇丰One(3197)",
            "Category: 身体 / 运动与健身",
        ]

    def _prompt_builder(**kwargs):
        captured_prompt_kwargs.update(kwargs)
        return "Prompt with bookkeeping schema."

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=_prompt_builder,
        bookkeeping_schema_provider=_bookkeeping_schema_provider,
    )

    await service(_graph_context())

    assert captured_prompt_kwargs["account_schema"] == [
        "Account: 汇丰One(3197)",
        "Category: 身体 / 运动与健身",
    ]


@pytest.mark.asyncio
async def test_synthesis_node_service_injects_active_goals_into_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.prompts.fragments import ActiveGoalSummary
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.orchestrator.tools import ResponseToolRegistry

    captured_prompt_kwargs: dict[str, object] = {}

    class _FakeResponsesAgentLoop:
        def __init__(
            self,
            *,
            client,
            custom_tool_handlers,
            tool_registry=None,
            **kwargs,
        ):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeTextDelta(text="Ready.")
            yield RuntimeCompleted(
                response_id="resp_active_goals_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    async def _active_goal_provider():
        return (
            ActiveGoalSummary(
                title="Keep runway above 5 months",
                priority="critical",
                scope="ledger",
                primary_metric="survival_runway.months >= 5 months",
                current_status="at_risk",
            ),
        )

    def _prompt_builder(**kwargs):
        captured_prompt_kwargs.update(kwargs)
        return "Prompt with active goals."

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=_prompt_builder,
        active_goal_provider=_active_goal_provider,
    )

    await service(_graph_context())

    active_goals = captured_prompt_kwargs["active_goals"]
    assert isinstance(active_goals, tuple)
    assert active_goals[0].title == "Keep runway above 5 months"


def test_unified_prompt_instructs_bookkeeping_suggest_before_propose() -> None:
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert "bookkeeping_suggest_defaults" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "propose_transaction" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "ask_user_question" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "top_account_confidence" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "top_category_confidence" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "match_basis = amount_only_fallback" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "must include exactly one budget tag" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "instead of creating a tagless transaction proposal"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "contains multiple independent transactions" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "ask separate clarification questions for each transaction"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "one question = one decision" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Never combine account + category" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "one question = one transaction" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "never bundle multiple user-mentioned spends" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "once per candidate line" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "recent_matches[].category_path" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "all lines can use 餐饮" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Budget tags are not categories" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "never use Fixed Expenses / Daily Expenses / Unexpected Expenses as "
        "category options" in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "never set untargeted categories to 0" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Treat housing/住房 as fixed" in UNIFIED_AGENT_SYSTEM_PROMPT


def test_unified_prompt_requires_summarized_transaction_descriptions() -> None:
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert (
        "For `propose_transaction` / `propose_transactions`, always set `description`"
        in (UNIFIED_AGENT_SYSTEM_PROMPT)
    )
    assert "short summarized line-item title" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Lightly summarize the user's wording" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "Do not include dates, times, amounts, currencies"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "三月三十一号工资" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "今天买牙膏78" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "和朋友吃 Feather & Bone 午餐 438.9" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "早餐麦当劳37.5" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "洗衣服36" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "早餐吃了麦当劳花了60" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`三月工资`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`牙膏`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`Feather & Bone 午餐`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`早餐麦当劳`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`洗衣`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`早餐吃了麦当劳`" in UNIFIED_AGENT_SYSTEM_PROMPT


def test_unified_prompt_requires_cross_currency_transfer_received_amount() -> None:
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert (
        "actual amount received in the destination account"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "market_fx_rates" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "ask_user_question" in UNIFIED_AGENT_SYSTEM_PROMPT


def test_unified_prompt_instructs_professional_installment_intake() -> None:
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert "propose_installment" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "installation" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "installment plan" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "statement-level conversion" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "amount or date-range hints" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "3 / 6 / 12 / 24" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "manual plan creation" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "conversion_context" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "Use **`ask_user_question` for every missing installment intake field**"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "and **`name`**" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "For `name`, offer 2-4 sensible title suggestions"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert (
        "Never ask any missing installment field in a plain-text chat reply"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "including a supposedly free-form `name`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "multiple rounds of **`ask_user_question`**" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "carry forward every previously confirmed installment field"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert (
        "Do not ask the user to reconfirm account/category/frequency"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "total_amount" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "currency" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "frequency" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "installments_total" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "installment_amount" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "category_id" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "tags" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Do not ask the user for `next_due_date`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "Never default `currency`, `frequency`, `start_date`, `category_id`, or `tags`"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )


def test_unified_prompt_forbids_fake_installment_recording_claims() -> None:
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert (
        "do not summarize or restate the plan in chat first"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert (
        "Never claim the installment was prepared or recorded unless "
        "`propose_installment` actually ran" in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "start_date" in UNIFIED_AGENT_SYSTEM_PROMPT


def test_unified_prompt_instructs_subscription_editor_contract() -> None:
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert "subscription_search" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "propose_subscription_change" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "`propose_subscription`" not in UNIFIED_AGENT_SYSTEM_PROMPT
    assert (
        "search existing subscriptions by name/source_url"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "only a unique strong match" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Multiple or weak subscription matches require `ask_user_question`" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert (
        "Missing required subscription fields for create/update/pause/resume/delete"
        in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "Prefer pause over delete" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "delete only removes the subscription plan, not history" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert (
        "Create requires explicit `name`, `amount`, `currency`, `frequency`, "
        "`billing_anchor_date`, `account_id`, `category_id`, `tags`, `auto_post`, "
        "and `active`"
    ) in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "no agent-side defaulting" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Update uses `subscription_id` plus `patch`" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "pause/resume/delete only target `subscription_id`" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "no inline edits" in UNIFIED_AGENT_SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_propose_transaction_resolves_labels_to_canonical_ids_before_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalRecord
    from vestry.orchestrator.tools import create_all_tools

    class _ProposalService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def create_group_transaction_batch(
            self,
            *,
            session_id: str,
            actor: str,
            title: str,
            summary: str,
            entries: list[dict[str, object]],
            assign_legacy_ids_for_single_item: bool = False,
            now: datetime | None = None,
        ):
            from vestry.application.services.proposal_models import (
                build_transaction_batch_document,
            )

            prepared = list(entries)
            if assign_legacy_ids_for_single_item and len(prepared) == 1:
                row = dict(prepared[0])
                row.setdefault("legacy_proposal_id", "prop_bookkeeping_1")
                prepared[0] = row
            for entry in prepared:
                self.calls.append({"payload": dict(entry["payload"])})  # type: ignore[arg-type]
            created = now or datetime.now(timezone.utc)
            return build_transaction_batch_document(
                session_id=session_id,
                actor=actor,
                title=title,
                summary=summary,
                created_at=created,
                expires_at=None,
                entries=prepared,  # type: ignore[arg-type]
            )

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
                proposal_id="prop_bookkeeping_1",
                session_id=session_id,
                actor=actor,
                action_type=action_type,
                summary=summary,
                details=details or {},
                impact_snapshot=impact_snapshot or {},
                payload=payload,
                status="pending",
                created_at=datetime(2026, 4, 2, 12, 0, tzinfo=timezone.utc),
            )

    class _Repo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [
                {"id": "8a6d7f20-8f58-4fbd-9af8-46f6cf5ff111", "name": "汇丰One(3197)"},
            ]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "0bd4fc37-16ae-4d37-b7d9-d54cd86cb222",
                    "name": "运动与健身",
                    "full_path": "身体 / 运动与健身",
                    "type": "expense",
                },
            ]

    proposal_service = _ProposalService()

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        lambda: _Repo(),
        raising=False,
    )

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    await registry.custom_tool_handlers["propose_transaction"](
        {
            "type": "expense",
            "amount": 1900.0,
            "currency": "HKD",
            "description": "Golflab 高尔夫",
            "date": "2026-04-01",
            "source_account_id": "汇丰One(3197)",
            "category_id": "身体 / 运动与健身",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    assert proposal_service.calls[0]["payload"] == {
        "type": "expense",
        "amount": 1900.0,
        "currency": "HKD",
        "description": "Golflab 高尔夫",
        "date": "2026-04-01",
        "source_account_id": "8a6d7f20-8f58-4fbd-9af8-46f6cf5ff111",
        "category_id": "0bd4fc37-16ae-4d37-b7d9-d54cd86cb222",
    }
