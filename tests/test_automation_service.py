from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

import pytest

from vestry.automation.capabilities import (
    AutomationCapability,
    AutomationCapabilityCatalog,
)
from vestry.automation.models import Automation, AutomationRun
from vestry.automation.service import AutomationConflictError, AutomationService
from vestry.automation.starter_experts import STARTER_EXPERTS
from vestry.automation.triggers import schedule_trigger
from vestry.presentation.schemas.automations import AutomationExecutionConfig


class InMemoryAutomationStore:
    def __init__(self) -> None:
        self.automations: dict[UUID, Automation] = {}
        self.runs: list[AutomationRun] = []
        self.reject_updates = False

    async def create_automation(self, automation: Automation) -> Automation:
        self.automations[automation.id] = automation
        return automation

    async def list_automations(self, *, user_id: str) -> list[Automation]:
        return [row for row in self.automations.values() if row.user_id == user_id]

    async def get_automation(
        self, *, user_id: str, automation_id: UUID
    ) -> Automation | None:
        row = self.automations.get(automation_id)
        return row if row is not None and row.user_id == user_id else None

    async def update_automation(
        self,
        automation: Automation,
        *,
        expected_version: int,
        cancel_queued: bool = False,
    ) -> Automation:
        del cancel_queued
        if self.reject_updates:
            raise LookupError(str(automation.id))
        current = self.automations.get(automation.id)
        if current is None or current.version != expected_version:
            raise LookupError(str(automation.id))
        self.automations[automation.id] = automation
        return automation

    async def enqueue_run(self, run: AutomationRun) -> AutomationRun:
        self.runs.append(run)
        return run


def _catalog(*names: str) -> AutomationCapabilityCatalog:
    return AutomationCapabilityCatalog(
        tuple(AutomationCapability(name=name) for name in names)
    )


@pytest.mark.asyncio
async def test_create_accepts_the_router_default_execution_config_shape() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
    )

    created = await service.create_automation(
        user_id="user-1",
        name="Default model brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config=AutomationExecutionConfig().model_dump(mode="json"),
    )

    assert created.execution_config == {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "options": {"mode": "deepseek-flash-effort-high"},
        "web_search": False,
        "skill_ids": [],
        "enabled_tool_names": [],
    }


@pytest.mark.asyncio
async def test_starter_experts_copy_proven_production_configs_idempotently() -> None:
    store = InMemoryAutomationStore()
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 8, 3, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(name="dream_profile_snapshot_read"),
                AutomationCapability(
                    name="dream_profile_commit",
                    is_read_only=False,
                ),
                AutomationCapability(name="budget_analyze_execution"),
                AutomationCapability(name="ledger_transactions_query"),
                AutomationCapability(name="quant_get_balance"),
                AutomationCapability(name="quant_get_expenses"),
            )
        ),
    )

    first = await service.ensure_starter_experts(
        user_id="new-user",
        timezone_name="Asia/Hong_Kong",
    )
    second = await service.ensure_starter_experts(
        user_id="new-user",
        timezone_name="Asia/Hong_Kong",
    )

    assert len(store.automations) == len(STARTER_EXPERTS) == 1
    assert [item.id for item in first] == [item.id for item in second]

    (cfo,) = first
    assert all(item.name != "Dream profile consolidation" for item in store.automations.values())

    assert cfo.name == "CFO 每周财务监控"
    assert cfo.triggers["root"]["schedule"] == {
        "kind": "cron",
        "expression": "0 20 * * 0",
        "timezone": "Asia/Hong_Kong",
    }
    assert cfo.execution_config == {
        "provider": "deepseek",
        "model": "deepseek-v4-pro",
        "options": {"mode": "deepseek-v4-pro-effort-high"},
        "skill_ids": ["pf-finance-manager", "pf-personal-finance-coach"],
        "web_search": False,
        "enabled_tool_names": [
            "budget_analyze_execution",
            "ledger_transactions_query",
            "quant_get_balance",
            "quant_get_expenses",
        ],
    }
    assert cfo.grants == ()
    assert "佳骏" not in cfo.instruction


@pytest.mark.asyncio
async def test_create_uses_one_prompt_and_separate_trigger_capabilities() -> None:
    store = InMemoryAutomationStore()
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        id_factory=lambda: UUID("00000000-0000-0000-0000-000000000122"),
        capability_catalog_provider=lambda: _catalog("quant_get_balance"),
    )
    triggers = schedule_trigger(
        {
            "kind": "cron",
            "expression": "0 9 * * *",
            "timezone": "Asia/Hong_Kong",
        }
    )

    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position in Chinese.",
        triggers=triggers,
        execution_config={"enabled_tool_names": ["quant_get_balance"]},
    )

    assert created.instruction == "Summarize my financial position in Chinese."
    assert created.triggers == triggers
    assert "template_id" not in created.execution_config


@pytest.mark.asyncio
async def test_create_and_update_persist_canonical_deepseek_low_mode() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Low effort brief",
        instruction="Summarize recent activity.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={
            "provider": "deepseek",
            "model": "deepseek-flash",
            "options": {"thinking": True, "reasoning_effort": "low"},
        },
    )

    assert created.execution_config == {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "options": {"mode": "deepseek-flash-effort-low"},
        "enabled_tool_names": [],
    }

    updated = await service.update_automation(
        user_id="user-1",
        automation_id=created.id,
        changes={
            "execution_config": {
                **created.execution_config,
                "model": "deepseek-flash",
                "options": {"thinking": True, "reasoning_effort": "low"},
            }
        },
    )

    assert updated.execution_config == {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "options": {"mode": "deepseek-flash-effort-low"},
        "enabled_tool_names": [],
    }


@pytest.mark.asyncio
async def test_create_derives_mutating_grants_from_normalized_capabilities() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(name="ledger_transactions_query"),
                AutomationCapability(
                    name="dream_profile_commit",
                    is_read_only=False,
                ),
            )
        ),
    )

    created = await service.create_automation(
        user_id="user-1",
        name="Recent spending",
        instruction="Summarize recent spending.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={
            "enabled_tool_names": [
                "ledger_transactions_query",
                "dream_profile_commit",
            ],
        },
    )

    assert created.execution_config["enabled_tool_names"] == [
        "ledger_transactions_query",
        "dream_profile_commit",
    ]
    assert created.grants == (
        {
            "tool_name": "dream_profile_commit",
            "actions": ["invoke"],
            "scope": {"user_id": "user-1"},
        },
    )


@pytest.mark.asyncio
async def test_update_preserves_retained_grant_scope_and_derives_new_grants() -> None:
    store = InMemoryAutomationStore()
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(
                    name="account_update",
                    is_read_only=False,
                ),
                AutomationCapability(
                    name="goal_update",
                    is_read_only=False,
                ),
            )
        ),
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Scoped updates",
        instruction="Maintain one account.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={"enabled_tool_names": ["account_update"]},
    )
    store.automations[created.id] = replace(
        created,
        grants=(
            {
                "tool_name": "account_update",
                "actions": ["invoke"],
                "scope": {"account_id": "account-1"},
            },
        ),
    )

    updated = await service.update_automation(
        user_id="user-1",
        automation_id=created.id,
        changes={
            "execution_config": {
                "enabled_tool_names": ["account_update", "goal_update"],
            }
        },
    )

    assert updated.grants == (
        {
            "tool_name": "account_update",
            "actions": ["invoke"],
            "scope": {"account_id": "account-1"},
        },
        {
            "tool_name": "goal_update",
            "actions": ["invoke"],
            "scope": {"user_id": "user-1"},
        },
    )


@pytest.mark.asyncio
async def test_create_rejects_explicit_grants_that_do_not_match_capabilities() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(
                    name="account_update",
                    is_read_only=False,
                ),
            )
        ),
    )

    with pytest.raises(
        ValueError,
        match="Automation grants are derived from enabled_tool_names",
    ):
        await service.create_automation(
            user_id="user-1",
            name="Broken grants",
            instruction="Maintain one account.",
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
            execution_config={"enabled_tool_names": ["account_update"]},
            grants=[],
        )


@pytest.mark.asyncio
async def test_create_rejects_capabilities_absent_from_live_catalog() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=AutomationCapabilityCatalog,
    )

    with pytest.raises(
        ValueError,
        match="unknown Automation capabilities: retired_finance_read",
    ):
        await service.create_automation(
            user_id="user-1",
            name="Broken brief",
            instruction="Summarize my financial position.",
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
            execution_config={"enabled_tool_names": ["retired_finance_read"]},
        )


@pytest.mark.asyncio
async def test_create_rejects_tool_calls_inside_the_prompt() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=lambda: _catalog("ledger_transactions_query"),
    )

    with pytest.raises(ValueError, match="must not contain tool calls"):
        await service.create_automation(
            user_id="user-1",
            name="Technical brief",
            instruction=(
                "Call quant_get_balance(include_breakdown=false), then summarize."
            ),
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
            execution_config={"enabled_tool_names": ["quant_get_balance"]},
        )

    with pytest.raises(ValueError, match="must not contain tool calls"):
        await service.create_automation(
            user_id="user-1",
            name="Leaked capability",
            instruction="Use ledger_transactions_query for the weekly review.",
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
        )

    with pytest.raises(ValueError, match="API-style parameters"):
        await service.create_automation(
            user_id="user-1",
            name="Leaked parameters",
            instruction='Build the review with period="this_week".',
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
        )


@pytest.mark.asyncio
async def test_create_accepts_business_markdown_with_snake_case_labels() -> None:
    service = AutomationService(
        store=InMemoryAutomationStore(),
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        capability_catalog_provider=lambda: _catalog("quant_get_balance"),
    )

    created = await service.create_automation(
        user_id="user-1",
        name="Friendly brief",
        instruction=(
            "Summarize the reporting_currency and use the `weekly_total` label "
            "in the Markdown table."
        ),
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )

    assert "reporting_currency" in created.instruction


@pytest.mark.asyncio
async def test_create_automation_defers_chat_session_until_first_attempt() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000123")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        id_factory=lambda: fixed_id,
    )

    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={"model": "gemini-3.5-flash"},
        grants=[],
    )

    listed = await service.list_automations(user_id="user-1")
    assert listed == [created]
    assert created.id == fixed_id
    assert not hasattr(created, "session_id")
    assert created.status == "active"
    assert created.execution_config == {
        "provider": "gemini",
        "model": "gemini-3.5-flash",
        "options": {"mode": "gemini-thinking"},
        "enabled_tool_names": [],
    }
    assert created.next_run_at == datetime(2026, 7, 10, 1, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_rebase_user_timezone_updates_schedule_projection_and_next_run() -> None:
    store = InMemoryAutomationStore()
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        id_factory=lambda: UUID("00000000-0000-0000-0000-000000000129"),
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )

    [updated] = await service.rebase_user_timezone(
        user_id="user-1",
        timezone_name="America/New_York",
    )

    assert updated.id == created.id
    assert updated.triggers["root"]["schedule"]["timezone"] == "America/New_York"
    assert updated.next_run_at == datetime(2026, 7, 10, 13, 0, tzinfo=timezone.utc)
    assert updated.version == created.version + 1


@pytest.mark.asyncio
async def test_pause_stops_future_claims_without_deleting_the_schedule() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000124")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        id_factory=lambda: fixed_id,
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )

    paused = await service.pause_automation(user_id="user-1", automation_id=created.id)

    assert paused.status == "paused"
    assert paused.next_run_at is None
    assert paused.pause_reason == "manual"
    assert paused.triggers == created.triggers
    assert paused.version == 2


@pytest.mark.asyncio
async def test_stale_definition_update_returns_a_conflict() -> None:
    store = InMemoryAutomationStore()
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    store.reject_updates = True

    with pytest.raises(
        AutomationConflictError,
        match="Automation changed; reload and retry",
    ):
        await service.pause_automation(
            user_id="user-1",
            automation_id=created.id,
        )

    assert store.automations[created.id] == created


@pytest.mark.asyncio
async def test_resume_recomputes_next_run_from_current_time() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000125")
    current = {"value": datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)}
    service = AutomationService(
        store=store,
        clock=lambda: current["value"],
        id_factory=lambda: fixed_id,
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    await service.pause_automation(user_id="user-1", automation_id=created.id)
    current["value"] = datetime(2026, 7, 10, 2, 0, tzinfo=timezone.utc)

    resumed = await service.resume_automation(
        user_id="user-1", automation_id=created.id
    )

    assert resumed.status == "active"
    assert resumed.next_run_at == datetime(2026, 7, 11, 1, 0, tzinfo=timezone.utc)
    assert resumed.pause_reason is None
    assert resumed.version == 3


@pytest.mark.asyncio
async def test_resume_canonicalizes_a_deterministic_legacy_model_binding() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000225")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        id_factory=lambda: fixed_id,
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    store.automations[created.id] = replace(
        created,
        status="paused",
        execution_config={"model": "gemini-3.5-flash"},
        pause_reason="AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2",
    )

    resumed = await service.resume_automation(
        user_id="user-1",
        automation_id=created.id,
    )

    assert resumed.status == "active"
    assert resumed.execution_config == {
        "provider": "gemini",
        "model": "gemini-3.5-flash",
        "options": {"mode": "gemini-thinking"},
        "enabled_tool_names": [],
    }


@pytest.mark.asyncio
async def test_resume_rejects_an_unresolvable_model_configuration() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000226")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        id_factory=lambda: fixed_id,
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    invalid = replace(
        created,
        status="paused",
        execution_config={"options": {"mode": "retired-mode"}},
        pause_reason="AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2",
    )
    store.automations[created.id] = invalid

    with pytest.raises(
        AutomationConflictError,
        match="model configuration is invalid",
    ):
        await service.resume_automation(
            user_id="user-1",
            automation_id=created.id,
        )

    assert store.automations[created.id] == invalid


@pytest.mark.asyncio
async def test_run_now_rejects_an_unresolvable_paused_model_configuration() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000227")
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        id_factory=lambda: fixed_id,
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    store.automations[created.id] = replace(
        created,
        status="paused",
        execution_config={"options": {"mode": "retired-mode"}},
        pause_reason="AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2",
    )

    with pytest.raises(
        AutomationConflictError,
        match="model configuration is invalid",
    ):
        await service.run_now(
            user_id="user-1",
            automation_id=created.id,
        )

    assert store.runs == []


@pytest.mark.asyncio
async def test_run_now_reports_a_retired_capability_as_a_capability_error() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000230")
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        id_factory=lambda: fixed_id,
        capability_catalog_provider=lambda: _catalog("goal_portfolio_read"),
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Goal brief",
        instruction="Summarize my financial goals.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={"enabled_tool_names": ["goal_portfolio_read"]},
    )
    store.automations[created.id] = replace(
        created,
        execution_config={
            **created.execution_config,
            "enabled_tool_names": ["quant_get_goals"],
        },
    )

    with pytest.raises(
        AutomationConflictError,
        match="capability configuration is invalid",
    ):
        await service.run_now(
            user_id="user-1",
            automation_id=created.id,
        )

    assert store.runs == []


@pytest.mark.asyncio
async def test_run_now_enqueues_only_a_canonical_model_snapshot() -> None:
    store = InMemoryAutomationStore()
    ids = iter(
        (
            UUID("00000000-0000-0000-0000-000000000228"),
            UUID("00000000-0000-0000-0000-000000000229"),
        )
    )
    service = AutomationService(
        store=store,
        clock=lambda: datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
        id_factory=lambda: next(ids),
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    store.automations[created.id] = replace(
        created,
        status="paused",
        execution_config={"model": "gemini-3.5-flash"},
    )

    run = await service.run_now(
        user_id="user-1",
        automation_id=created.id,
    )

    assert run.config_snapshot == {
        "provider": "gemini",
        "model": "gemini-3.5-flash",
        "options": {"mode": "gemini-thinking"},
        "enabled_tool_names": [],
    }
    assert store.runs == [run]


@pytest.mark.asyncio
async def test_resume_after_failure_pause_resets_consecutive_failure_counter() -> None:
    store = InMemoryAutomationStore()
    fixed_id = UUID("00000000-0000-0000-0000-000000000127")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        id_factory=lambda: fixed_id,
    )
    created = await service.create_automation(
        user_id="user-1",
        name="Morning brief",
        instruction="Summarize my financial position.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    store.automations[created.id] = replace(
        created,
        status="paused",
        next_run_at=None,
        consecutive_failures=3,
        pause_reason="consecutive_failures",
    )

    resumed = await service.resume_automation(
        user_id="user-1",
        automation_id=created.id,
    )

    assert resumed.status == "active"
    assert resumed.consecutive_failures == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "reason"),
    [
        (["retired_tool"], "unknown Automation capabilities: retired_tool"),
        (["offline_tool"], "unavailable Automation capabilities: offline_tool"),
        ("read_balance", "enabled_tool_names must be an array"),
        ([42], "enabled_tool_names entries must be strings"),
    ],
)
async def test_invalid_capabilities_preserve_reason_and_fail_closed_across_paths(
    enabled: object, reason: str
) -> None:
    store = InMemoryAutomationStore()
    service = AutomationService(
        store=store,
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(name="read_balance"),
                AutomationCapability(name="offline_tool", is_executable=False),
            )
        ),
    )
    definition = {
        "user_id": "user-1",
        "name": "Balance brief",
        "instruction": "Summarize my balances.",
        "triggers": schedule_trigger(
            {"kind": "cron", "expression": "0 9 * * *", "timezone": "UTC"}
        ),
    }
    with pytest.raises(ValueError) as create_error:
        await service.create_automation(
            **definition, execution_config={"enabled_tool_names": enabled}
        )
    assert str(create_error.value) == reason
    assert store.automations == {}

    created = await service.create_automation(
        **definition, execution_config={"enabled_tool_names": ["read_balance"]}
    )
    with pytest.raises(ValueError) as update_error:
        await service.update_automation(
            user_id="user-1",
            automation_id=created.id,
            changes={"execution_config": {"enabled_tool_names": enabled}},
        )
    assert str(update_error.value) == reason
    assert store.automations[created.id] == created

    # Simulate a persisted definition from another runtime or an older release.
    persisted = replace(
        created,
        execution_config={**created.execution_config, "enabled_tool_names": enabled},
    )
    store.automations[created.id] = persisted
    for action, verb in (
        (service.run_now, "running"),
        (service.resume_automation, "resuming"),
    ):
        with pytest.raises(AutomationConflictError) as conflict:
            await action(user_id="user-1", automation_id=created.id)
        assert str(conflict.value) == (
            "Automation capability configuration is invalid; "
            f"update it before {verb}: {reason}"
        )
        assert store.automations[created.id] == persisted
        assert store.runs == []

    repaired = await service.update_automation(
        user_id="user-1",
        automation_id=created.id,
        changes={"execution_config": {"enabled_tool_names": ["read_balance"]}},
    )
    queued = await service.run_now(user_id="user-1", automation_id=created.id)
    assert queued.config_snapshot == repaired.execution_config
    assert queued.config_snapshot["enabled_tool_names"] == ["read_balance"]
    assert queued.grants_snapshot == ()
