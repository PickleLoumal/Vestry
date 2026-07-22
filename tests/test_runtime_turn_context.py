from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.ledger.tenancy import (
    get_ledger_owner_user_id,
    set_ledger_owner_user_id,
)
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    ProviderName,
    thaw_json_value,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.runtime.turn_context import RuntimeTurnContext


def test_chat_stream_context_round_trips_graph_metadata_shape() -> None:
    mentions = [
        {
            "type": "account",
            "id": "acc-1",
            "label_snapshot": "HSBC One",
            "account_type": "asset",
            "currency_code": "HKD",
            "card_network": "unionpay",
            "card_last4": "1785",
        },
        {
            "type": "unsupported",
            "id": "ignored",
            "label_snapshot": "Ignored",
        },
    ]
    tool_runtime_state = {
        "discovered_capabilities": [
            {
                "tool_ref": "risk_optimize_allocation@1",
                "schema_digest": "sha256:schema",
                "catalog_revision": "sha256:catalog",
                "discovered_at_turn": 1,
                "source": "bm25",
            }
        ],
        "permission_overrides": {"call-1": "allow"},
    }

    context = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="Review @HSBC One spending",
        session_id="sess-1",
        provider=ProviderName.GEMINI,
        provider_model="gemini-test",
        actor="dev-token",
        user_id="tenant-1",
        current_route=" /budgets/2026-04 ",
        active_ledger_id=" demo ",
        enable_web_search=True,
        mentions=mentions,
        surface="agents.ws.user_turn",
        parent_interaction_id="parent-1",
        branch_id="branch-1",
        branch_origin_id="origin-1",
        tool_runtime_state=tool_runtime_state,
    )

    metadata = context.to_graph_metadata()
    assert metadata == {
        "session_id": "sess-1",
        "actor": "dev-token",
        "user_id": "tenant-1",
        "surface": "agents.ws.user_turn",
        "branch_id": "branch-1",
        "parent_interaction_id": "parent-1",
        "branch_origin_id": "origin-1",
        "mentions": [
            {
                "type": "account",
                "id": "acc-1",
                "label_snapshot": "HSBC One",
                "account_type": "asset",
                "currency_code": "HKD",
                "card_network": "unionpay",
                "card_last4": "1785",
            }
        ],
        "mentioned_account_ids": ["acc-1"],
        "current_route": "/budgets/2026-04",
        "active_ledger_id": "demo",
        "native_web_search_enabled": True,
        "tool_runtime_state": tool_runtime_state,
    }

    request = context.to_graph_request()
    restored = RuntimeTurnContext.from_graph_request(request)

    assert restored.run_id == "run-1"
    assert restored.query == "Review @HSBC One spending"
    assert restored.provider == "gemini"
    assert restored.provider_model == "gemini-test"
    assert restored.session_id == "sess-1"
    assert restored.actor == "dev-token"
    assert restored.user_id == "tenant-1"
    assert restored.mentioned_account_ids == ("acc-1",)
    assert restored.to_graph_metadata() == metadata
    assert restored.to_provider_metadata(provider="gemini") == {
        "session_id": "sess-1",
        "actor": "dev-token",
        "user_id": "tenant-1",
            "surface": "agents.ws.user_turn",
        "branch_id": "branch-1",
        "parent_interaction_id": "parent-1",
        "branch_origin_id": "origin-1",
        "current_route": "/budgets/2026-04",
        "active_ledger_id": "demo",
        "provider": "gemini",
        "original_query": "Review @HSBC One spending",
    }


def test_graph_request_adapter_preserves_metadata_shape_when_using_fallbacks() -> None:
    request = GraphRunRequest(
        run_id="run-2",
        query="Hello",
        provider=ProviderName.XAI,
        thread_id="thread-fallback",
        metadata={"surface": "test"},
    )

    context = RuntimeTurnContext.from_graph_request(request)

    assert context.session_id == "thread-fallback"
    assert context.retrieval_session_id() == "thread-fallback"
    assert context.to_graph_metadata() == {"surface": "test"}


def test_graph_request_user_id_falls_back_to_actor() -> None:
    """Regression: a graph request carrying ``actor`` but no ``user_id`` must
    not collapse tenancy to None (which ``install_runtime_scopes`` would turn
    into the first-created-ledger fallback). Mirror ``from_chat_stream``."""
    request = GraphRunRequest(
        run_id="run-actor-only",
        query="Hello",
        provider=ProviderName.XAI,
        thread_id="thread-1",
        metadata={"actor": "tenant-7", "surface": "test"},
    )

    context = RuntimeTurnContext.from_graph_request(request)

    assert context.actor == "tenant-7"
    assert context.user_id == "tenant-7"


def test_permission_resume_context_preserves_resume_payload_and_runtime_state() -> None:
    tool_runtime_state = {
        "discovered_capabilities": [],
        "content_replacements": [
            {
                "call_id": "call-heavy",
                "tool_name": "heavy_tool",
                "reference_id": "ref-1",
                "original_char_count": 5000,
                "model_char_count": 1000,
            }
        ],
    }
    resume_payload = {
        "call_id": "call-ask",
        "tool_name": "propose_transaction",
        "approved": True,
        "previous_response_id": "resp-1",
        "prepared_outputs": [
            {
                "type": "function_call_output",
                "call_id": "call-before",
                "output": '{"ok": true}',
            }
        ],
        "attribution_snapshot_before_permission": {
            "run_id": "run-resume",
            "session_id": "sess-resume",
            "sources": [],
            "evidence": [],
            "evidence_spans": [],
            "handles": [],
            "formulas": [],
        },
    }

    context = RuntimeTurnContext.from_tool_permission_resume(
        run_id="run-resume",
        query="Continue after approval",
        session_id="sess-resume",
        provider="xai",
        provider_model="grok-test",
        actor="dev-token",
        user_id="tenant-1",
        tool_runtime_state=tool_runtime_state,
        tool_permission_resume=resume_payload,
    )

    metadata = context.to_graph_metadata()

    assert metadata["session_id"] == "sess-resume"
    assert metadata["actor"] == "dev-token"
    assert metadata["user_id"] == "tenant-1"
    assert metadata["surface"] == "agents.ws.tool_permission"
    assert metadata["provider"] == "xai"
    assert "native_web_search_enabled" not in metadata
    assert thaw_json_value(metadata["tool_runtime_state"]) == tool_runtime_state
    assert thaw_json_value(metadata["tool_permission_resume"]) == resume_payload

    restored = RuntimeTurnContext.from_graph_request(context.to_graph_request())
    assert restored.tool_runtime_state == tool_runtime_state
    assert restored.tool_permission_resume == resume_payload
    assert restored.to_provider_metadata(
        provider="xai",
        include_original_query=False,
    ) == {
        "session_id": "sess-resume",
        "actor": "dev-token",
        "user_id": "tenant-1",
        "surface": "agents.ws.tool_permission",
        "provider": "xai",
    }


def test_permission_resume_restores_complete_original_turn_context() -> None:
    original = RuntimeTurnContext.from_chat_stream(
        run_id="run-branch-1",
        query="Compare @Checking with current market evidence",
        session_id="sess-branch-1",
        provider="glm",
        provider_model="glm-5.2",
        provider_options={"thinking": True, "reasoning_effort": "max"},
        actor="tenant-1",
        user_id="tenant-1",
        current_route="/accounts",
        active_ledger_id="ledger-1",
        enable_web_search=True,
        mentions=[
            {
                "type": "account",
                "id": "account-1",
                "label_snapshot": "Checking",
                "currency_code": "HKD",
            }
        ],
        surface="agents.ws.edit",
        parent_interaction_id="parent-1",
        branch_id="branch-1",
        branch_origin_id="origin-1",
        extra_metadata={"actor_role": "owner", "custom_scope": "private"},
    )

    resumed = RuntimeTurnContext.from_tool_permission_resume(
        run_id=original.run_id,
        query=original.query,
        session_id=original.session_id or "",
        provider=original.provider,
        provider_model=original.provider_model,
        actor="tenant-1",
        user_id="tenant-1",
        tool_runtime_state={"discovered_capabilities": []},
        extra_metadata=original.to_resume_snapshot(),
    )

    assert resumed.provider_options == {
        "thinking": True,
        "reasoning_effort": "max",
    }
    assert resumed.user_id == "tenant-1"
    assert resumed.surface == "agents.ws.edit"
    assert resumed.current_route == "/accounts"
    assert resumed.active_ledger_id == "ledger-1"
    assert resumed.native_web_search_enabled is True
    assert resumed.mentioned_account_ids == ("account-1",)
    assert resumed.branch_id == "branch-1"
    assert resumed.parent_interaction_id == "parent-1"
    assert resumed.branch_origin_id == "origin-1"
    assert resumed.extra_metadata == {
        "actor_role": "owner",
        "custom_scope": "private",
    }
    assert resumed.tool_runtime_state == {
        "discovered_capabilities": []
    }


def test_turn_context_helpers_build_tool_pool_and_skill_activation_scope() -> None:
    context = RuntimeTurnContext.from_chat_stream(
        run_id="run-3",
        query="Budget help",
        session_id="sess-3",
        provider="gemini",
        provider_model="gemini-test",
        actor="dev-token",
        current_route="/budgets/2026-04",
        active_ledger_id="demo",
    )

    assert context.tool_pool_request() == ToolPoolRequest(
        provider="gemini",
        model="gemini-test",
        route="langgraph",
        mode="chat",
    )
    assert context.skill_activation_context() == {
        "current_route": "/budgets/2026-04",
        "active_ledger_id": "demo",
        "actor_role": None,
    }


def test_automation_context_scopes_tools_skills_and_grants() -> None:
    grants = [
        {
            "tool_name": "dream_profile_commit",
            "actions": ["invoke"],
            "resource_scope": {},
        }
    ]
    context = RuntimeTurnContext.from_chat_stream(
        run_id="automation-attempt-1",
        query="Run the Dream consolidation.",
        session_id="automation-session-1",
        provider="gemini",
        provider_model="gemini-test",
        actor="tenant-1",
        extra_metadata={
            "automation_id": "automation-1",
            "automation_run_id": "occurrence-1",
            "automation_skill_ids": ["dream-profile"],
            "automation_enabled_tool_names": [
                "dream_profile_snapshot_read",
                "dream_profile_commit",
            ],
            "automation_grants": grants,
            "automation_trigger_evidence": [
                {
                    "source": "ledger",
                    "kind": "metric",
                    "label": "Cafe",
                    "display_value": "HKD 400.00",
                    "locator": "events[id=test].payload.reporting_amount",
                    "numeric_value": "400.00",
                    "unit": "currency",
                    "currency": "HKD",
                    "scope": "user_financial",
                }
            ],
        },
    )

    restored = RuntimeTurnContext.from_graph_request(context.to_graph_request())

    assert restored.automation_skill_ids() == ("dream-profile",)
    observation = restored.automation_trigger_evidence()[0]
    assert observation.numeric_value == Decimal("400.00")
    assert observation.scope == "user_financial"
    assert restored.tool_pool_request() == ToolPoolRequest(
        provider="gemini",
        model="gemini-test",
        route="langgraph",
        mode="automation",
        enabled_tool_names=frozenset(
            {
                "Skill",
                "automation_memory_append",
                "dream_profile_snapshot_read",
                "dream_profile_commit",
            }
        ),
        automation_id="automation-1",
        automation_user_id="tenant-1",
        automation_grants=tuple(grants),
    )


def test_automation_web_search_adds_only_the_native_search_tools() -> None:
    context = RuntimeTurnContext.from_chat_stream(
        run_id="automation-attempt-2",
        query="Research today's market changes.",
        session_id="automation-session-2",
        provider="xai",
        provider_model="grok-test",
        actor="tenant-1",
        enable_web_search=True,
        extra_metadata={
            "automation_id": "automation-2",
            "automation_enabled_tool_names": [],
        },
    )

    restored = RuntimeTurnContext.from_graph_request(context.to_graph_request())

    assert restored.tool_pool_request().enabled_tool_names == frozenset(
        {"automation_memory_append", "web_search", "x_search"}
    )


def test_runtime_scope_exposes_provider_model_for_domain_tools() -> None:
    from vestry.orchestrator.runtime_context import (
        get_runtime_provider,
        get_runtime_provider_model,
    )

    context = RuntimeTurnContext.from_chat_stream(
        run_id="run-provider-scope",
        query="Run a provider-aware tool",
        session_id="session-provider-scope",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
    )

    with context.install_runtime_scopes(memory_service=None):
        assert get_runtime_provider() == "glm"
        assert get_runtime_provider_model() == "glm-5.2"

    assert get_runtime_provider() is None
    assert get_runtime_provider_model() is None


def test_runtime_scope_resets_ledger_owner_after_exception() -> None:
    set_ledger_owner_user_id("outer-user")
    context = RuntimeTurnContext.from_chat_stream(
        run_id="run-4",
        query="Remember this",
        session_id="sess-4",
        provider="xai",
        provider_model=None,
        actor="dev-token",
        user_id="tenant-4",
    )

    try:
        with (
            pytest.raises(RuntimeError, match="boom"),
            context.install_runtime_scopes(memory_service=None),
        ):
            assert get_ledger_owner_user_id() == "tenant-4"
            raise RuntimeError("boom")
        assert get_ledger_owner_user_id() == "outer-user"
    finally:
        set_ledger_owner_user_id(None)


def test_work_activity_ids_are_stable_within_and_distinct_across_frontiers() -> None:
    initial = RuntimeTurnContext.from_chat_stream(
        run_id="run-activity",
        query="Analyze spending",
        session_id="session-activity",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
        extra_metadata={"intent_lease_id": "lease-initial"},
    )
    permission = initial.with_tool_permission_resume({"call_id": "call-1"})
    recovered = initial.with_intent_resume(
        {"lease_id": "lease-recovered", "frontier_index": 2}
    )

    initial_id = initial.work_activity_item_id("reviewing_context")
    assert initial_id == initial.work_activity_item_id("reviewing_context")
    assert permission.work_activity_item_id("reviewing_context") != initial_id
    assert recovered.work_activity_item_id("reviewing_context") != initial_id
    assert permission.work_activity_item_id(
        "reviewing_context"
    ) != recovered.work_activity_item_id("reviewing_context")
