from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from vestry.ledger.tenancy import (
    get_ledger_owner_user_id,
    set_ledger_owner_user_id,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.models import TurnRequest
from vestry.runtime.providers.contracts import ProviderName


@pytest.mark.parametrize("continuation", ["intent_resume", "tool_permission_resume"])
def test_persisted_context_does_not_embed_or_traverse_continuation(continuation):
    class UnreadableContinuation(dict):
        def items(self):
            raise AssertionError("Context must not traverse the checkpoint graph")

    context = TurnContextSnapshot.from_chat_stream(
        run_id="run",
        query="continue",
        session_id="thread",
        provider="deepseek",
        provider_model="deepseek-flash",
        actor="owner",
        timezone="Asia/Hong_Kong",
        business_date="2026-11-16",
    )
    expected = context.to_resume_snapshot()
    resumed = replace(context, **{continuation: UnreadableContinuation(loop_state={})})
    assert resumed.to_resume_snapshot() == expected
    assert resumed.to_provider_metadata() == context.to_provider_metadata()
    # Explicit in-process handoff retains the continuation. Only the durable
    # context projection excludes it, so repeated pauses cannot nest checkpoints.
    payload = {"loop_state": {"response_items": [{"id": "item"}]}}
    resumed = replace(context, **{continuation: payload})
    assert resumed.to_metadata()[continuation] == payload
    restored = TurnContextSnapshot.from_turn_request(resumed.to_turn_request())
    assert getattr(restored, continuation) == payload
    assert restored.to_resume_snapshot() == expected


def test_business_date_is_pinned_at_admission_and_survives_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.ledger.business_date import ledger_business_date
    from vestry.runtime.loop import context as context_module

    monkeypatch.setattr(
        context_module,
        "ledger_business_date",
        lambda **_kwargs: date(2026, 8, 5),
    )
    admitted = TurnContextSnapshot.from_chat_stream(
        run_id="run-midnight",
        query="Review the last 90 days",
        session_id="session-midnight",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
        timezone="Asia/Shanghai",
    )

    assert admitted.business_date == "2026-08-05"
    resume_snapshot = admitted.to_resume_snapshot()
    assert resume_snapshot["business_date"] == "2026-08-05"
    assert resume_snapshot["turn_resume_schema_version"] == 2

    monkeypatch.setattr(
        context_module,
        "ledger_business_date",
        lambda **_kwargs: date(2026, 8, 6),
    )
    resumed = TurnContextSnapshot.from_resume_snapshot(
        run_id=admitted.run_id,
        query=admitted.query,
        session_id=admitted.session_id or "",
        provider=admitted.provider,
        provider_model=admitted.provider_model,
        actor="tenant-1",
        intent_resume={"lease_id": "lease-1", "frontier_index": 2},
        extra_metadata=resume_snapshot,
    )

    assert resumed.business_date == "2026-08-05"
    assert resumed.timezone == "Asia/Shanghai"
    assert resumed.intent_resume is not None
    with resumed.install_runtime_scopes():
        assert ledger_business_date() == date(2026, 8, 5)


def test_resume_snapshot_rejects_old_business_date_schema() -> None:
    admitted = TurnContextSnapshot.from_chat_stream(
        run_id="run-old-resume",
        query="continue",
        session_id="session-old-resume",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
    )
    snapshot = admitted.to_resume_snapshot()
    snapshot["turn_resume_schema_version"] = 1

    with pytest.raises(ValueError, match="turn resume schema"):
        TurnContextSnapshot.from_resume_snapshot(
            run_id=admitted.run_id,
            query=admitted.query,
            provider=admitted.provider,
            provider_model=admitted.provider_model,
            session_id=admitted.session_id or "",
            actor="tenant-1",
            extra_metadata=snapshot,
        )


def test_resume_snapshot_requires_original_timezone() -> None:
    admitted = TurnContextSnapshot.from_chat_stream(
        run_id="run-missing-timezone",
        query="continue",
        session_id="session-missing-timezone",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
    )
    snapshot = admitted.to_resume_snapshot()
    snapshot.pop("timezone")

    with pytest.raises(ValueError, match="missing timezone"):
        TurnContextSnapshot.from_turn_request(
            TurnRequest(
                run_id=admitted.run_id,
                query=admitted.query,
                provider=admitted.provider,
                provider_model=admitted.provider_model,
                session_id=admitted.session_id,
                metadata=snapshot,
            )
        )


def test_chat_stream_context_round_trips_turn_request_metadata() -> None:
    mentions = [
        {
            "type": "account",
            "id": "acc-1",
            "label_snapshot": "HSBC One",
            "account_type": "asset",
            "currency_code": "HKD",
            "card_network": "unionpay",
            "card_last4": "1785",
            "is_system": True,
            "system_purpose": "goal_funding",
            "managed_by_goal_id": "goal-1",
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
                "tool_ref": "synthetic_read@1",
                "schema_digest": "sha256:schema",
                "catalog_revision": "sha256:catalog",
                "discovered_at_turn": 1,
                "source": "bm25",
            }
        ],
        "permission_overrides": {"call-1": "allow"},
    }

    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-1",
        query="Review @HSBC One spending",
        session_id="sess-1",
        provider=ProviderName.GEMINI,
        provider_model="gemini-test",
        actor="dev-token",
        user_id="tenant-1",
        timezone="Asia/Hong_Kong",
        business_date="2026-08-05",
        current_route=" /budgets/2026-04 ",
        active_ledger_id=" demo ",
        enable_web_search=True,
        mentions=mentions,
        surface="agents.ws.turn_start",
        tool_runtime_state=tool_runtime_state,
    )

    metadata = context.to_metadata()
    assert metadata == {
        "session_id": "sess-1",
        "actor": "dev-token",
        "user_id": "tenant-1",
        "surface": "agents.ws.turn_start",
        "timezone": "Asia/Hong_Kong",
        "business_date": "2026-08-05",
        "mentions": [
            {
                "type": "account",
                "id": "acc-1",
                "label_snapshot": "HSBC One",
                "account_type": "asset",
                "currency_code": "HKD",
                "card_network": "unionpay",
                "card_last4": "1785",
                "is_system": True,
                "system_purpose": "goal_funding",
                "managed_by_goal_id": "goal-1",
            }
        ],
        "mentioned_account_ids": ["acc-1"],
        "current_route": "/budgets/2026-04",
        "active_ledger_id": "demo",
        "web_search_enabled": True,
        "tool_runtime_state": tool_runtime_state,
    }

    request = context.to_turn_request()
    restored = TurnContextSnapshot.from_turn_request(request)

    assert restored.run_id == "run-1"
    assert restored.query == "Review @HSBC One spending"
    assert restored.provider == "gemini"
    assert restored.provider_model == "gemini-test"
    assert restored.session_id == "sess-1"
    assert restored.actor == "dev-token"
    assert restored.user_id == "tenant-1"
    assert restored.mentioned_account_ids == ("acc-1",)
    assert restored.to_metadata() == metadata
    assert restored.to_provider_metadata(provider="gemini") == {
        "session_id": "sess-1",
        "actor": "dev-token",
        "user_id": "tenant-1",
        "surface": "agents.ws.turn_start",
        "timezone": "Asia/Hong_Kong",
        "business_date": "2026-08-05",
        "current_route": "/budgets/2026-04",
        "active_ledger_id": "demo",
        "provider": "gemini",
        "original_query": "Review @HSBC One spending",
    }


def test_turn_request_preserves_session_and_metadata_shape() -> None:
    request = TurnRequest(
        run_id="run-2",
        query="Hello",
        provider=ProviderName.XAI,
        session_id="session-1",
        metadata={
            "surface": "test",
            "timezone": "Asia/Hong_Kong",
            "business_date": "2026-08-05",
        },
    )

    context = TurnContextSnapshot.from_turn_request(request)

    assert context.session_id == "session-1"
    assert context.retrieval_session_id() == "session-1"
    assert context.to_metadata() == {
        "surface": "test",
        "timezone": "Asia/Hong_Kong",
        "business_date": "2026-08-05",
    }


def test_turn_request_user_id_falls_back_to_actor() -> None:
    """Regression: a turn request carrying ``actor`` but no ``user_id`` must
    not collapse tenancy to None (which ``install_runtime_scopes`` would turn
    into the first-created-ledger fallback). Mirror ``from_chat_stream``."""
    request = TurnRequest(
        run_id="run-actor-only",
        query="Hello",
        provider=ProviderName.XAI,
        session_id="session-1",
        metadata={"actor": "tenant-7", "surface": "test"},
    )

    context = TurnContextSnapshot.from_turn_request(request)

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

    context = TurnContextSnapshot.from_resume_snapshot(
        run_id="run-resume",
        query="Continue after approval",
        session_id="sess-resume",
        provider="xai",
        provider_model="grok-test",
        actor="dev-token",
        user_id="tenant-1",
        tool_runtime_state=tool_runtime_state,
        tool_permission_resume=resume_payload,
        extra_metadata={
            "turn_resume_schema_version": 2,
            "business_date": "2026-08-06",
            "timezone": "Asia/Hong_Kong",
            "surface": "agents.ws.tool_permission",
        },
    )

    metadata = context.to_metadata()

    assert metadata["session_id"] == "sess-resume"
    assert metadata["actor"] == "dev-token"
    assert metadata["user_id"] == "tenant-1"
    assert metadata["surface"] == "agents.ws.tool_permission"
    assert metadata["provider"] == "xai"
    assert "web_search_enabled" not in metadata
    assert thaw_json_value(metadata["tool_runtime_state"]) == tool_runtime_state
    assert thaw_json_value(metadata["tool_permission_resume"]) == resume_payload

    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())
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
        "timezone": context.timezone,
        "business_date": context.business_date,
        "provider": "xai",
    }


def test_permission_resume_restores_complete_original_turn_context() -> None:
    original = TurnContextSnapshot.from_chat_stream(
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
        extra_metadata={"actor_role": "owner", "custom_scope": "private"},
    )

    resumed = TurnContextSnapshot.from_resume_snapshot(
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
    assert resumed.web_search_enabled is True
    assert resumed.mentioned_account_ids == ("account-1",)
    assert resumed.extra_metadata == {
        "actor_role": "owner",
        "custom_scope": "private",
    }
    assert resumed.tool_runtime_state == {"discovered_capabilities": []}


def test_turn_context_helpers_build_tool_pool_and_skill_assignment() -> None:
    context = TurnContextSnapshot.from_chat_stream(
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
        route="vestry_loop",
        mode="chat",
    )
    assert context.allowed_skill_ids_for_turn() is None


def test_automation_context_scopes_tools_skills_and_grants() -> None:
    grants = [
        {
            "tool_name": "dream_profile_commit",
            "actions": ["invoke"],
            "resource_scope": {},
        }
    ]
    context = TurnContextSnapshot.from_chat_stream(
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

    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())

    assert restored.automation_skill_ids() == ("dream-profile",)
    assert restored.allowed_skill_ids_for_turn() == ("dream-profile",)
    observation = restored.automation_trigger_evidence()[0]
    assert observation.numeric_value == Decimal("400.00")
    assert observation.scope == "user_financial"
    assert restored.tool_pool_request() == ToolPoolRequest(
        provider="gemini",
        model="gemini-test",
        route="vestry_loop",
        mode="automation",
        enabled_tool_names=frozenset(
            {
                "Skill",
                "automation_finalize",
                "dream_profile_snapshot_read",
                "dream_profile_commit",
            }
        ),
        automation_id="automation-1",
        automation_user_id="tenant-1",
        automation_grants=tuple(grants),
    )


def test_automation_web_access_adds_search_and_fetch_tools() -> None:
    context = TurnContextSnapshot.from_chat_stream(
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

    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())

    assert restored.tool_pool_request().enabled_tool_names == frozenset(
        {"automation_finalize", "web_search", "web_fetch"}
    )
    assert restored.allowed_skill_ids_for_turn() == ()


def test_automation_context_preserves_canonical_capability_snapshot() -> None:
    context = TurnContextSnapshot.from_chat_stream(
        run_id="automation-attempt-legacy",
        query="Review recent spending.",
        session_id="automation-session-legacy",
        provider="deepseek",
        provider_model="deepseek-test",
        actor="tenant-1",
        extra_metadata={
            "automation_id": "automation-legacy",
            "automation_enabled_tool_names": ["ledger_transactions_query"],
            "automation_grants": [
                {
                    "tool_name": "ledger_transactions_query",
                    "actions": ["invoke"],
                    "scope": {"user_id": "tenant-1"},
                }
            ],
        },
    )

    request = context.tool_pool_request()

    assert request.enabled_tool_names == frozenset(
        {"automation_finalize", "ledger_transactions_query"}
    )
    assert request.automation_grants[0]["tool_name"] == "ledger_transactions_query"


def test_runtime_scope_exposes_provider_model_for_domain_tools() -> None:
    from vestry.orchestrator.runtime_context import (
        get_runtime_model_profile_id,
        get_runtime_provider,
        get_runtime_provider_model,
    )

    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-provider-scope",
        query="Run a provider-aware tool",
        session_id="session-provider-scope",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
        extra_metadata={"model_profile_id": "glm-5.2-effort-max"},
    )

    with context.install_runtime_scopes():
        assert get_runtime_provider() == "glm"
        assert get_runtime_provider_model() == "glm-5.2"
        assert get_runtime_model_profile_id() == "glm-5.2-effort-max"

    assert get_runtime_provider() is None
    assert get_runtime_provider_model() is None
    assert get_runtime_model_profile_id() is None


def test_runtime_scope_resets_ledger_owner_after_exception() -> None:
    set_ledger_owner_user_id("outer-user")
    context = TurnContextSnapshot.from_chat_stream(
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
            context.install_runtime_scopes(),
        ):
            assert get_ledger_owner_user_id() == "tenant-4"
            raise RuntimeError("boom")
        assert get_ledger_owner_user_id() == "outer-user"
    finally:
        set_ledger_owner_user_id(None)


def test_work_activity_ids_are_stable_within_and_distinct_across_frontiers() -> None:
    initial = TurnContextSnapshot.from_chat_stream(
        run_id="run-activity",
        query="Analyze spending",
        session_id="session-activity",
        provider="glm",
        provider_model="glm-5.2",
        actor="tenant-1",
        extra_metadata={"intent_lease_id": "lease-initial"},
    )
    permission = initial.with_tool_permission_resume({"call_id": "call-1"})
    recovered = TurnContextSnapshot.from_resume_snapshot(
        run_id=initial.run_id,
        query=initial.query,
        session_id=initial.session_id or "",
        provider=initial.provider,
        provider_model=initial.provider_model,
        actor=initial.actor or "tenant-1",
        user_id=initial.user_id,
        intent_resume={"lease_id": "lease-recovered", "frontier_index": 2},
        extra_metadata=initial.to_resume_snapshot(),
    )

    initial_id = initial.work_activity_item_id("reviewing_context")
    assert initial_id == initial.work_activity_item_id("reviewing_context")
    assert permission.work_activity_item_id("reviewing_context") != initial_id
    assert recovered.work_activity_item_id("reviewing_context") != initial_id
    assert permission.work_activity_item_id(
        "reviewing_context"
    ) != recovered.work_activity_item_id("reviewing_context")

    first_search = initial.work_activity_item_id(
        "web_search",
        instance_key="provider-turn-0:item-search-1",
    )
    second_search = initial.work_activity_item_id(
        "web_search",
        instance_key="provider-turn-0:item-search-2",
    )
    assert first_search == initial.work_activity_item_id(
        "web_search",
        instance_key="provider-turn-0:item-search-1",
    )
    assert first_search != second_search
    assert "item-search" not in first_search

    with pytest.raises(ValueError, match="instance key"):
        initial.work_activity_item_id("web_search", instance_key="  ")

    compaction_id = initial.context_compaction_item_id("cw_1")
    assert compaction_id == initial.context_compaction_item_id("cw_1")
    assert compaction_id == "context-compaction:run-activity:cw_1"
    with pytest.raises(ValueError, match="window_id"):
        initial.context_compaction_item_id("  ")
