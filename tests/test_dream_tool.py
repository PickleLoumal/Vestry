"""Dream consolidation through the unified Chat tool contract."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from vestry.config import Settings
from vestry.infrastructure.rag.dream import DreamResult, DreamRunner
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_policy import (
    AutomationToolPolicyEngine,
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    build_langgraph_tool_pool_request,
)
from vestry.orchestrator.tools import create_tool_registry
from vestry.orchestrator.tools_dream import (
    DREAM_CONSOLIDATE_TOOL_NAME,
    DREAM_CONSOLIDATE_TOOL_SCHEMA,
    make_dream_consolidate_handler,
)
from vestry.runtime import ArtifactPayload


class _UnexpectedRunnerFactory:
    def __call__(self, **_kwargs: Any):
        raise AssertionError("DreamRunner must not be created without runtime identity")


@pytest.mark.asyncio
async def test_dream_tool_rejects_calls_without_runtime_actor_scope() -> None:
    handler = make_dream_consolidate_handler(
        _UnexpectedRunnerFactory(),
        user_id_resolver=lambda: None,
        provider_resolver=lambda: "xai",
        provider_model_resolver=lambda: "grok-test",
    )

    result = await handler({})

    assert result == {
        "ok": False,
        "status": "error",
        "error": "no_runtime_identity",
        "summary": (
            "Dream consolidation was not started because the current Chat "
            "user could not be resolved."
        ),
    }
    assert "user_id" not in DREAM_CONSOLIDATE_TOOL_SCHEMA["properties"]


class _RecordingRunner:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.revision_id = uuid4()

    async def run(self, **kwargs: Any) -> DreamResult:
        self.calls.append(kwargs)
        progress = kwargs["progress"]
        await progress(
            {
                "event": "gate_checked",
                "phase": "gate",
                "message": "Dream gate checked",
                "payload": {
                    "status": "ok",
                    "sessions_since_last": 4,
                    "inventory_size": 7,
                    "profile_candidate_count": 2,
                    "detail": "safe gate detail",
                },
            }
        )
        await progress(
            {
                "event": "input_evidence_loaded",
                "phase": "evidence",
                "message": "Dream input evidence loaded",
                "payload": {
                    "transactions": [{"description": "private transaction text"}],
                    "transaction_count": 5,
                    "transaction_total": 19,
                    "sessions": [{"query": "private chat prompt"}],
                    "session_count": 3,
                },
            }
        )
        await progress(
            {
                "event": "profile_llm_completed",
                "phase": "profile",
                "message": "Dream profile model call completed",
                "payload": {
                    "provider": "gemini",
                    "model": "gemini-test",
                    "usage": {"input_tokens": 120, "output_tokens": 30},
                    "latency_ms": 42.5,
                },
            }
        )
        await progress(
            {
                "event": "profile_planned",
                "phase": "profile",
                "message": "Dream profile plan prepared",
                "payload": {
                    "planned": True,
                    "proposed_title": "private generated title",
                    "section_patches": [{"content": "private generated profile"}],
                },
            }
        )
        return DreamResult(
            status="applied",
            ops_proposed=1,
            ops_applied=1,
            rewritten_ids=(self.revision_id,),
        )


@pytest.mark.asyncio
async def test_dream_tool_runs_in_chat_scope_and_returns_redacted_audit_artifact(
) -> None:
    runner = _RecordingRunner()
    factory_calls: list[dict[str, str | None]] = []

    def factory(*, provider: str | None, provider_model: str | None):
        factory_calls.append({"provider": provider, "provider_model": provider_model})
        return runner

    handler = make_dream_consolidate_handler(
        factory,
        user_id_resolver=lambda: "user-42",
        provider_resolver=lambda: "gemini",
        provider_model_resolver=lambda: "gemini-test",
    )

    result = await handler({"force": True})

    assert factory_calls == [
        {"provider": "gemini", "provider_model": "gemini-test"}
    ]
    assert runner.calls[0]["user_id"] == "user-42"
    assert runner.calls[0]["force"] is True
    assert result["ok"] is True
    assert result["status"] == "applied"
    assert result["ops_proposed"] == 1
    assert result["ops_applied"] == 1
    assert result["profile_revision_ids"] == [str(runner.revision_id)]
    assert result["provider"] == "gemini"
    assert result["provider_model"] == "gemini-test"
    assert result["_artifacts"] == [result["artifact"]]

    artifact = ArtifactPayload.model_validate(result["artifact"])
    assert artifact.kind == "json"
    assert artifact.mime_type == "application/vnd.vestry.dream-audit+json"
    audit = dict(artifact.data)
    assert audit["gate"] == {
        "status": "ok",
        "sessions_since_last": 4,
        "inventory_size": 7,
        "profile_candidate_count": 2,
        "detail": "safe gate detail",
    }
    assert audit["evidence"] == {
        "transaction_count": 5,
        "transaction_total": 19,
        "session_count": 3,
    }
    assert audit["usage"] == {"input_tokens": 120, "output_tokens": 30}
    assert audit["latency_ms"] == 42.5
    serialized = str(result)
    assert "private transaction text" not in serialized
    assert "private chat prompt" not in serialized
    assert "private generated title" not in serialized
    assert "private generated profile" not in serialized


@pytest.mark.asyncio
async def test_dream_tool_inherits_identity_and_model_from_real_runtime_scope() -> None:
    runner = _RecordingRunner()
    factory_calls: list[dict[str, str | None]] = []

    def factory(*, provider: str | None, provider_model: str | None):
        factory_calls.append({"provider": provider, "provider_model": provider_model})
        return runner

    handler = make_dream_consolidate_handler(factory)

    with set_runtime_identity(
        user_id="automation-owner",
        session_id="automation:abc",
        provider="gemini",
        provider_model="gemini-automation",
    ):
        result = await handler({})

    assert result["ok"] is True
    assert factory_calls == [
        {"provider": "gemini", "provider_model": "gemini-automation"}
    ]
    assert runner.calls[0]["user_id"] == "automation-owner"
    assert runner.calls[0]["force"] is False


@pytest.mark.asyncio
async def test_dream_tool_raises_when_runner_reports_error() -> None:
    class _ErrorRunner:
        async def run(self, **_kwargs: Any) -> DreamResult:
            return DreamResult(
                status="error",
                reason="apply_failed",
                error="private provider failure details",
            )

    handler = make_dream_consolidate_handler(
        lambda **_kwargs: _ErrorRunner(),
        user_id_resolver=lambda: "user-42",
        provider_resolver=lambda: "gemini",
        provider_model_resolver=lambda: "gemini-test",
    )

    with pytest.raises(RuntimeError, match="Dream consolidation failed") as exc:
        await handler({})

    assert "private provider failure details" not in str(exc.value)


@pytest.mark.asyncio
async def test_dream_tool_redacts_exceptions_raised_directly_by_runner() -> None:
    class _ExplodingRunner:
        async def run(self, **_kwargs: Any) -> DreamResult:
            raise RuntimeError("postgresql://user:secret@private-host/provider-key")

    handler = make_dream_consolidate_handler(
        lambda **_kwargs: _ExplodingRunner(),
        user_id_resolver=lambda: "user-42",
        provider_resolver=lambda: "gemini",
        provider_model_resolver=lambda: "gemini-test",
    )

    with pytest.raises(RuntimeError, match="Dream consolidation failed") as exc:
        await handler({})

    assert "secret" not in str(exc.value)
    assert exc.value.__cause__ is None


@pytest.mark.asyncio
async def test_dream_runner_emits_safe_profile_model_usage_for_tool_audit() -> None:
    response_text = json.dumps(
        {
            "profile_title": "Updated profile",
            "section_patches": [
                {
                    "key": "cashflow_profile",
                    "action": "replace",
                    "content": "A private generated profile section.",
                }
            ],
            "evidence_ids": [],
            "confidence": 0.8,
        }
    )
    client = MagicMock(enabled=True)
    client.create = AsyncMock(
        return_value={
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": response_text}],
                }
            ],
            "usage": {"input_tokens": 91, "output_tokens": 27},
        }
    )
    resolved = SimpleNamespace(
        client=client,
        name=SimpleNamespace(value="gemini"),
        model="gemini-resolved",
    )
    registry = MagicMock()
    registry.resolve.return_value = resolved
    runner = DreamRunner(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=registry,
        settings=Settings(
            use_curated_memory=False,
            dream_enabled=True,
            extract_memories_model="fallback-model",
        ),
        provider="gemini",
        provider_model="gemini-requested",
        dream_profiles=MagicMock(),
    )
    events: list[dict[str, Any]] = []

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    payload = await runner._invoke_profile_llm(
        user_id="user-42",
        candidates=[],
        existing_profile_body="Private existing profile",
        recent_transaction_evidence="Private transaction evidence",
        conversation_style_evidence="Private conversation evidence",
        progress=progress,
    )

    assert payload is not None
    assert len(events) == 1
    event = events[0]
    assert event["event"] == "profile_llm_completed"
    assert event["payload"]["provider"] == "gemini"
    assert event["payload"]["model"] == "gemini-resolved"
    assert event["payload"]["usage"] == {
        "input_tokens": 91,
        "output_tokens": 27,
    }
    assert event["payload"]["latency_ms"] >= 0
    serialized = str(event)
    assert "Private existing profile" not in serialized
    assert "Private transaction evidence" not in serialized
    assert "Private conversation evidence" not in serialized
    assert "A private generated profile section" not in serialized


def test_dream_tool_is_registered_as_an_approval_gated_chat_write() -> None:
    registry = create_tool_registry(
        quant_agent=MagicMock(),
        scout_agent=MagicMock(),
        proposal_service=MagicMock(),
        include_runtime_skill_tool=False,
        dream_runner_factory=_UnexpectedRunnerFactory(),
    )

    tool_def = registry.get(DREAM_CONSOLIDATE_TOOL_NAME)

    assert tool_def is not None
    assert tool_def.input_schema == DREAM_CONSOLIDATE_TOOL_SCHEMA
    assert tool_def.semantics.is_read_only(None) is False
    assert tool_def.semantics.is_concurrent_safe(None) is False
    assert tool_def.semantics.always_load is True
    assert tool_def.display.group == "memory"
    assert tool_def.display.result_kind == "artifact_ref"
    assert tool_def.results.never_persist is False
    decision = build_default_tool_policy_engine().evaluate(
        ToolPermissionContext(
            call_id="call-dream",
            tool_name=DREAM_CONSOLIDATE_TOOL_NAME,
            arguments={},
            tool_def=tool_def,
            request_ctx=build_langgraph_tool_pool_request(
                provider="xai",
                model="grok-test",
            ),
        )
    )
    assert decision.decision == "ask"
    assert decision.rule_id == "mutating-tool"


def test_dream_automation_grant_normalizes_force_and_rejects_force_true() -> None:
    registry = create_tool_registry(
        quant_agent=MagicMock(),
        scout_agent=MagicMock(),
        proposal_service=MagicMock(),
        include_runtime_skill_tool=False,
        dream_runner_factory=_UnexpectedRunnerFactory(),
    )
    tool_def = registry.get(DREAM_CONSOLIDATE_TOOL_NAME)
    assert tool_def is not None
    grant = {
        "tool_name": DREAM_CONSOLIDATE_TOOL_NAME,
        "actions": ["invoke"],
        "scope": {"user_id": "automation-owner", "force": False},
    }
    request_ctx = ToolPoolRequest(
        provider="xai",
        model="grok-test",
        route="langgraph",
        mode="automation",
        enabled_tool_names=frozenset({DREAM_CONSOLIDATE_TOOL_NAME}),
        automation_id="dream-automation",
        automation_user_id="automation-owner",
        automation_grants=(grant,),
    )
    engine = AutomationToolPolicyEngine()
    validator = tool_def.permissions.validate_input
    assert validator is not None

    def evaluate(arguments: dict[str, Any]):
        normalized = validator(arguments)
        return normalized, engine.evaluate(
            ToolPermissionContext(
                call_id="call-dream",
                tool_name=DREAM_CONSOLIDATE_TOOL_NAME,
                arguments=normalized,
                tool_def=tool_def,
                request_ctx=request_ctx,
            )
        )

    omitted_args, omitted = evaluate({})
    false_args, explicit_false = evaluate({"force": False})
    true_args, force_true = evaluate({"force": True})

    assert omitted_args == {"force": False}
    assert false_args == {"force": False}
    assert true_args == {"force": True}
    assert omitted.decision == "allow"
    assert omitted.rule_id == "automation-grant"
    assert explicit_false.decision == "allow"
    assert explicit_false.rule_id == "automation-grant"
    assert force_true.decision == "ask"
    assert force_true.rule_id == "automation-grant-required"


def test_dream_runner_factory_reuses_runner_for_runtime_provider_model(
    monkeypatch,
) -> None:
    from vestry import config as config_module
    from vestry.presentation.dependencies import providers

    memory = MagicMock()
    curated = MagicMock()
    provider_registry = MagicMock()
    monkeypatch.setattr(providers, "get_memory_service", lambda: memory)
    monkeypatch.setattr(providers, "get_curated_memory_service", lambda: curated)
    monkeypatch.setattr(
        providers,
        "get_langgraph_provider_registry",
        lambda: provider_registry,
    )
    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: Settings(dream_enabled=True),
    )
    providers.get_dream_runner_factory.cache_clear()
    factory = providers.get_dream_runner_factory()

    assert factory is not None
    first = factory(provider="gemini", provider_model="gemini-runtime")
    second = factory(provider="gemini", provider_model="gemini-runtime")
    other = factory(provider="xai", provider_model="grok-runtime")
    assert first is second
    assert first is not other
    assert first.provider == "gemini"
    assert first.provider_model == "gemini-runtime"
    assert other.provider == "xai"
    assert other.provider_model == "grok-runtime"

    providers.get_dream_runner_factory.cache_clear()


def test_dream_runner_factory_is_disabled_by_kill_switch(monkeypatch) -> None:
    from vestry import config as config_module
    from vestry.presentation.dependencies import providers

    def unexpected_memory_service():
        raise AssertionError("disabled Dream must not initialize memory services")

    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: Settings(dream_enabled=False),
    )
    monkeypatch.setattr(
        providers,
        "get_memory_service",
        unexpected_memory_service,
    )
    providers.get_dream_runner_factory.cache_clear()

    factory = providers.get_dream_runner_factory()
    registry = create_tool_registry(
        quant_agent=MagicMock(),
        scout_agent=MagicMock(),
        proposal_service=MagicMock(),
        include_runtime_skill_tool=False,
        dream_runner_factory=factory,
    )

    assert factory is None
    assert registry.get(DREAM_CONSOLIDATE_TOOL_NAME) is None

    providers.get_dream_runner_factory.cache_clear()


def test_legacy_dream_run_channel_is_absent_but_profile_api_remains() -> None:
    from vestry.presentation.app import app

    paths = set(app.openapi()["paths"])

    assert "/memory/dream/profile" in paths
    assert not any(path.startswith("/memory/dream/runs") for path in paths)
    assert "/memory/dream/status" not in paths
    assert not any(path.startswith("/admin/memory/dream/runs") for path in paths)


def test_legacy_dream_run_contract_is_removed_from_active_source_files() -> None:
    root = Path(__file__).resolve().parents[1]
    hook_source = (root / "frontend/src/hooks/useCuratedMemory.ts").read_text()
    admin_schema_source = (
        root / "vestry/presentation/schemas/admin.py"
    ).read_text()
    admin_test_source = (root / "tests/test_admin_memory_routes.py").read_text()

    for legacy_token in (
        "dream/runs",
        "DreamRunSummary",
        "subscribeDreamRunEvents",
        "useDreamStatus",
        "useDreamRunCancel",
    ):
        assert legacy_token not in hook_source
    assert "DreamProfileResponse" in hook_source
    assert "class DreamRun" not in admin_schema_source
    assert "class DreamStatusResponse" not in admin_schema_source
    assert "legacy Dream run route migrated" not in admin_test_source
    assert "legacy Dream SSE migrated" not in admin_test_source
    assert not (root / "vestry/application/services/dream_models.py").exists()
    assert not (root / "frontend/src/pages/quant/activityTimeline.ts").exists()
    assert not (root / "frontend/src/pages/quant/activityTimeline.test.ts").exists()


def test_dream_migration_backfills_paused_automation_and_preserves_legacy_history(
) -> None:
    root = Path(__file__).resolve().parents[1]
    migration = (
        root
        / "supabase/migrations/20260710000200_migrate_dream_to_automation.sql"
    ).read_text(encoding="utf-8")
    lowered = migration.lower()

    assert "insert into memory.automations" in lowered
    assert "rag_memory_curated" in lowered
    assert "rag_profile_signals" in lowered
    assert "rag_user_dream_preferences" in lowered
    assert "elsif" not in lowered
    assert lowered.count(
        "insert into dream_automation_candidates (user_id, preference)"
    ) == 2
    assert "from memory.rag_user_dream_preferences" in lowered
    assert "from public.rag_user_dream_preferences" in lowered
    assert "on conflict (user_id) do update" in lowered
    assert "'memory_dream_consolidate'" in lowered
    assert "'dream-profile'" in lowered
    assert "'asia/hong_kong'" in lowered
    assert "'0 3 * * *'" in lowered
    assert (
        "jsonb_build_object('user_id', user_id, 'force', false)" in lowered
    )
    assert "'paused'" in lowered
    assert "pause_reason" in lowered
    assert "'migrated_requires_enable'" in lowered
    assert "dream_enabled" in lowered
    assert "explicitly resume" in lowered
    assert "\n        'active'," not in lowered
    assert "remain historical source data" in lowered
    assert "no longer reads, writes, or exposes that transport" in lowered
    assert "drop table if exists" not in lowered
    assert "drop function if exists" not in lowered
    assert (
        root / "vestry/runtime/skills/library/dream-profile/SKILL.md"
    ).is_file()
