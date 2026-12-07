"""Application service for durable Automation definitions and run lifecycle."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timezone
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import UUID, uuid4

from vestry.automation.capabilities import (
    AutomationCapabilityCatalog,
)
from vestry.automation.events import AutomationDomainEvent
from vestry.automation.instruction import validate_automation_instruction
from vestry.automation.memory_store import AutomationMemoryStore
from vestry.automation.models import (
    Automation,
    AutomationAttemptContext,
    AutomationInsightResult,
    AutomationMemoryStatus,
    AutomationRun,
    AutomationRunAttempt,
    AutomationRunResult,
    AutomationRunStatus,
    AutomationRunTrigger,
    AutomationStatus,
    ClaimedAutomationRun,
)
from vestry.automation.starter_experts import STARTER_EXPERTS
from vestry.automation.triggers import (
    apply_schedule_timezone,
    compute_next_schedule_match,
    validate_trigger_expression,
)
from vestry.logging import get_logger
from vestry.orchestrator.chat_model_modes import normalize_automation_model_config

if TYPE_CHECKING:
    from vestry.application.services.session_read_state import SessionReadStateStore

logger = get_logger(__name__)

_DEFAULT_AUTOMATION_AVATAR_COLORS = (
    "#111827",
    "#4338CA",
    "#67E8F9",
    "#F472B6",
)


def _normalize_automation_meta(
    meta: Mapping[str, Any] | None,
    *,
    fallback_seed: str,
) -> dict[str, Any]:
    raw = dict(meta or {})
    avatar_value = raw.get("avatar")
    avatar = dict(avatar_value) if isinstance(avatar_value, Mapping) else {}
    variant = str(avatar.get("variant") or "marble").strip()
    if variant != "marble":
        raise ValueError("avatar variant must be marble")
    seed = str(avatar.get("seed") or fallback_seed).strip()
    if not seed or len(seed) > 255:
        raise ValueError("avatar seed must contain 1 to 255 characters")
    colors_value = avatar.get("colors")
    colors = (
        [str(color).strip().upper() for color in colors_value]
        if isinstance(colors_value, list)
        else list(_DEFAULT_AUTOMATION_AVATAR_COLORS)
    )
    if not 3 <= len(colors) <= 6:
        raise ValueError("avatar colors must contain 3 to 6 colors")
    if any(
        len(color) != 7
        or not color.startswith("#")
        or any(char not in "0123456789ABCDEF" for char in color[1:])
        for color in colors
    ):
        raise ValueError("avatar colors must be six-digit hex colors")
    return {
        "avatar": {
            "variant": variant,
            "seed": seed,
            "colors": colors,
        },
    }


def _reconcile_automation_grants(
    catalog: AutomationCapabilityCatalog,
    *,
    enabled_names: object,
    existing_grants: Sequence[Mapping[str, Any]],
    user_id: str,
) -> tuple[dict[str, Any], ...]:
    enabled = catalog.normalize_enabled(enabled_names)
    defaults = catalog.build_grants(
        enabled,
        scope={"user_id": user_id},
    )
    reconciled = {str(grant["tool_name"]): dict(grant) for grant in defaults}
    for raw_grant in existing_grants:
        canonical = catalog.canonical_name(raw_grant.get("tool_name"))
        if canonical not in reconciled:
            continue
        normalized = catalog.normalize_grants(
            (raw_grant,),
            enabled_names=enabled,
        )
        if normalized:
            reconciled[canonical] = normalized[0]
    return tuple(reconciled[str(grant["tool_name"])] for grant in defaults)


class AutomationNotFoundError(LookupError):
    pass


class AutomationConflictError(RuntimeError):
    pass


class AutomationModelConfigurationError(ValueError):
    """The persisted provider/model/mode selection is not canonical."""


class AutomationCapabilityConfigurationError(ValueError):
    """The persisted Automation tool allowlist is not canonical."""


class AutomationStore(Protocol):
    async def create_automation(self, automation: Automation) -> Automation: ...

    async def list_automations(self, *, user_id: str) -> list[Automation]: ...

    async def automation_page(
        self,
        *,
        user_id: str,
        query: str,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> tuple[list[Automation], int, bool]: ...

    async def run_page(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> tuple[list[AutomationRun], int, bool]: ...

    async def get_automation(
        self, *, user_id: str, automation_id: UUID
    ) -> Automation | None: ...

    async def update_automation(
        self,
        automation: Automation,
        *,
        expected_version: int,
        cancel_queued: bool = False,
    ) -> Automation: ...

    async def delete_automation(self, *, user_id: str, automation_id: UUID) -> bool: ...

    async def touch_projection(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        updated_at: datetime,
    ) -> bool: ...

    async def enqueue_run(self, run: AutomationRun) -> AutomationRun: ...

    async def ingest_event(
        self, event: AutomationDomainEvent
    ) -> list[AutomationRun]: ...

    async def materialize_due_runs(
        self,
        *,
        now: datetime,
        user_id: str | None,
        limit: int,
    ) -> list[AutomationRun]: ...

    async def claim_next_run(
        self,
        *,
        now: datetime,
        lease_expires_at: datetime,
        worker_id: str,
        user_id: str | None,
    ) -> ClaimedAutomationRun | None: ...

    async def list_runnable_user_ids(
        self,
        *,
        now: datetime,
        limit: int,
    ) -> list[str]: ...

    async def recover_expired_leases(
        self,
        *,
        now: datetime,
        user_id: str | None,
        limit: int,
    ) -> list[AutomationRun]: ...

    async def heartbeat_attempt(
        self,
        *,
        chat_run_id: str,
        worker_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> bool: ...

    async def touch_attempt(
        self,
        *,
        chat_run_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> bool: ...

    async def get_attempt_context(
        self,
        *,
        chat_run_id: str,
    ) -> AutomationAttemptContext | None: ...

    async def stage_memory_update(
        self,
        *,
        chat_run_id: str,
        bullets: tuple[str, ...],
        now: datetime,
    ) -> AutomationRunAttempt | None: ...

    async def complete_attempt(
        self,
        *,
        chat_run_id: str,
        now: datetime,
        result: AutomationRunResult | None = None,
        memory_status: AutomationMemoryStatus = AutomationMemoryStatus.APPENDED,
        memory_error: str | None = None,
    ) -> AutomationRun | None: ...

    async def fail_attempt(
        self,
        *,
        chat_run_id: str,
        error: str,
        now: datetime,
        retryable: bool = True,
        memory_status: AutomationMemoryStatus | None = None,
        memory_error: str | None = None,
    ) -> AutomationRun | None: ...

    async def mark_needs_approval(
        self,
        *,
        chat_run_id: str,
        reason: str,
        now: datetime,
    ) -> AutomationRun | None: ...

    async def list_runs(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        run_id: UUID | None = None,
    ) -> list[AutomationRun]: ...

    async def list_run_sessions(self, *, user_id: str) -> list[tuple[UUID, str]]: ...

    async def retire_system_chat_runs(
        self, *, user_id: str, automation_id: UUID, version: int
    ) -> None: ...

    async def list_recent_runs(
        self, *, user_id: str, automation_ids: list[UUID], since: datetime
    ) -> list[AutomationRun]: ...

    async def list_overview_runs(
        self, *, user_id: str, automation_ids: list[UUID]
    ) -> list[AutomationRun]: ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AutomationService:
    """Owns Automation invariants while delegating storage atomics to a store."""

    def __init__(
        self,
        *,
        store: AutomationStore,
        clock: Callable[[], datetime] = _utc_now,
        id_factory: Callable[[], UUID] = uuid4,
        session_read_store: SessionReadStateStore | None = None,
        memory_store: AutomationMemoryStore | None = None,
        capability_catalog_provider: Callable[
            [], AutomationCapabilityCatalog
        ] = AutomationCapabilityCatalog,
    ) -> None:
        self._store = store
        self._clock = clock
        self._id_factory = id_factory
        self._session_read_store = session_read_store
        self._memory_store = memory_store
        self._capability_catalog_provider = capability_catalog_provider

    async def _update_definition(
        self,
        automation: Automation,
        *,
        expected_version: int,
        cancel_queued: bool,
    ) -> Automation:
        try:
            updated = await self._store.update_automation(
                automation,
                expected_version=expected_version,
                cancel_queued=cancel_queued,
            )
        except LookupError as exc:
            raise AutomationConflictError(
                "Automation changed; reload and retry"
            ) from exc
        return updated

    @staticmethod
    def _normalize_execution_config(
        execution_config: Mapping[str, Any],
        *,
        catalog: AutomationCapabilityCatalog,
    ) -> dict[str, Any]:
        try:
            config = normalize_automation_model_config(execution_config)
        except ValueError as exc:
            raise AutomationModelConfigurationError(str(exc)) from exc
        try:
            config["enabled_tool_names"] = catalog.normalize_enabled(
                config.get("enabled_tool_names", [])
            )
        except ValueError as exc:
            raise AutomationCapabilityConfigurationError(str(exc)) from exc
        return config

    async def create_automation(
        self,
        *,
        user_id: str,
        name: str,
        instruction: str,
        triggers: Mapping[str, Any],
        meta: Mapping[str, Any] | None = None,
        execution_config: Mapping[str, Any] | None = None,
        grants: Sequence[Mapping[str, Any]] | None = None,
        automation_id: UUID | None = None,
        kind: Literal["user", "system"] = "user",
    ) -> Automation:
        owner = user_id.strip()
        normalized_name = name.strip()
        catalog = self._capability_catalog_provider()
        normalized_instruction = validate_automation_instruction(
            instruction,
            capability_names=catalog.instruction_names,
        )
        config = self._normalize_execution_config(
            execution_config or {},
            catalog=catalog,
        )
        if not owner:
            raise ValueError("user_id is required")
        if not normalized_name:
            raise ValueError("name is required")
        now = self._clock().astimezone(timezone.utc)
        normalized_triggers = validate_trigger_expression(dict(triggers))
        next_run_at = compute_next_schedule_match(normalized_triggers, after=now)
        resolved_automation_id = automation_id or self._id_factory()
        normalized_meta = _normalize_automation_meta(
            meta,
            fallback_seed=str(resolved_automation_id),
        )
        derived_grants = _reconcile_automation_grants(
            catalog,
            enabled_names=config["enabled_tool_names"],
            existing_grants=(),
            user_id=owner,
        )
        if grants is not None:
            supplied_grants = catalog.normalize_grants(
                grants,
                enabled_names=config["enabled_tool_names"],
            )
            if supplied_grants != derived_grants:
                raise ValueError(
                    "Automation grants are derived from enabled_tool_names"
                )
        automation = Automation(
            id=resolved_automation_id,
            user_id=owner,
            name=normalized_name,
            kind=kind,
            instruction=normalized_instruction,
            status=AutomationStatus.ACTIVE,
            triggers=normalized_triggers,
            meta=normalized_meta,
            execution_config=config,
            grants=derived_grants,
            next_run_at=next_run_at,
            event_cursor_at=now,
            created_at=now,
            updated_at=now,
        )
        created = await self._store.create_automation(automation)
        if self._memory_store is not None:
            try:
                await asyncio.to_thread(
                    self._memory_store.ensure,
                    automation_id=created.id,
                    name=created.name,
                )
            except Exception as exc:
                logger.exception(
                    "automation_memory_initialization_failed",
                    automation_id=str(created.id),
                    error=str(exc),
                )
                await self._store.delete_automation(
                    user_id=owner,
                    automation_id=created.id,
                )
                raise AutomationConflictError(
                    "Automation memory could not be initialized"
                ) from exc
        return created

    async def ensure_starter_experts(
        self,
        *,
        user_id: str,
        timezone_name: str,
    ) -> list[Automation]:
        """Create the built-in expert set once, safely resuming partial attempts."""

        owner = user_id.strip()
        if not owner:
            raise ValueError("user_id is required")

        provisioned: list[Automation] = []
        for definition in STARTER_EXPERTS:
            automation_id = definition.automation_id(user_id=owner)
            existing = await self._store.get_automation(
                user_id=owner,
                automation_id=automation_id,
            )
            if existing is not None:
                provisioned.append(existing)
                continue

            try:
                created = await self.create_automation(
                    user_id=owner,
                    automation_id=automation_id,
                    name=definition.name,
                    instruction=definition.instruction,
                    triggers=definition.triggers(timezone_name=timezone_name),
                    execution_config=definition.execution_config(),
                )
            except Exception:
                # Concurrent session exchanges derive the same stable ids. If
                # another request won the insert, use its completed definition;
                # otherwise preserve the original failure for the next login retry.
                created = await self._store.get_automation(
                    user_id=owner,
                    automation_id=automation_id,
                )
                if created is None:
                    raise
            provisioned.append(created)

        return provisioned

    async def ensure_overview_insights(
        self, *, user_id: str, timezone_name: str
    ) -> None:
        """Seed ordinary daily/event Automations, including the initial rolling week."""
        from datetime import timedelta
        from zoneinfo import ZoneInfo

        from vestry.automation.insights import INSIGHT_DEFINITIONS

        now = self._clock().astimezone(UTC)
        today = now.astimezone(ZoneInfo(timezone_name)).date()
        recent = await self._store.list_recent_runs(
            user_id=user_id,
            automation_ids=[d.automation_id(user_id) for d in INSIGHT_DEFINITIONS],
            since=now - timedelta(days=8),
        )
        seeded = {
            (
                r.automation_id,
                r.config_snapshot.get("insight_scope", {}).get("date"),
                r.definition_version,
            )
            for r in recent
            if r.status != AutomationRunStatus.CANCELLED
            and r.config_snapshot.get("insight_scope", {}).get("timezone")
            == timezone_name
        }
        for definition in INSIGHT_DEFINITIONS:
            instruction, execution_config = definition.snapshot()
            automation_id = definition.automation_id(user_id)
            automation = await self._store.get_automation(
                user_id=user_id, automation_id=automation_id
            )
            if automation is None:
                try:
                    automation = await self.create_automation(
                        user_id=user_id,
                        automation_id=automation_id,
                        name=definition.name,
                        kind="system",
                        instruction=instruction,
                        triggers=definition.triggers(timezone_name),
                        execution_config=execution_config,
                    )
                except Exception:
                    automation = await self._store.get_automation(
                        user_id=user_id, automation_id=automation_id
                    )
                    if automation is None:
                        raise
            # A presence callback may have begun before a background prompt
            # update. Never let its old snapshot overwrite the new definition.
            if definition.snapshot() != (instruction, execution_config):
                continue
            desired_config = self._normalize_execution_config(
                execution_config,
                catalog=self._capability_catalog_provider(),
            )
            desired_triggers = definition.triggers(timezone_name)
            definition_changed = (
                automation.instruction != instruction
                or automation.execution_config != desired_config
                or automation.triggers != desired_triggers
            )
            if automation.kind != "system" or definition_changed:
                automation = await self._update_definition(
                    replace(
                        automation,
                        kind="system",
                        instruction=instruction,
                        execution_config=desired_config,
                        triggers=desired_triggers,
                        version=automation.version + int(definition_changed),
                    ),
                    expected_version=automation.version,
                    cancel_queued=False,
                )
            await self._store.retire_system_chat_runs(
                user_id=user_id, automation_id=automation.id, version=automation.version
            )
            if automation.status != AutomationStatus.ACTIVE:
                continue
            for offset in range(7 if definition.key == "daily_transactions" else 1):
                day = (today - timedelta(days=offset)).isoformat()
                if (automation_id, day, automation.version) in seeded:
                    continue
                await self._store.enqueue_run(
                    AutomationRun(
                        id=self._id_factory(),
                        automation_id=automation.id,
                        user_id=user_id,
                        trigger=AutomationRunTrigger.MANUAL,
                        status=AutomationRunStatus.QUEUED,
                        occurrence_key=f"insight-bootstrap:v{automation.version}:{timezone_name}:{day}",
                        scheduled_for=None,
                        available_at=now,
                        instruction_snapshot=automation.instruction,
                        config_snapshot={
                            **automation.execution_config,
                            "insight_scope": {"date": day},
                        },
                        grants_snapshot=automation.grants,
                        definition_version=automation.version,
                        created_at=now,
                        updated_at=now,
                    )
                )

    async def complete_insight(
        self, *, chat_run_id: str, result: AutomationInsightResult
    ):
        return await self._store.complete_attempt(
            chat_run_id=chat_run_id,
            now=self._clock(),
            result=result,
            memory_status=AutomationMemoryStatus.PENDING,
        )

    async def read_insights(self, *, user_id: str, timezone_name: str):
        from datetime import timedelta

        from vestry.automation.insights import (
            INSIGHT_DEFINITIONS,
            OverviewInsights,
            project_insight_feed,
        )

        now = self._clock().astimezone(UTC)
        ids = [d.automation_id(user_id) for d in INSIGHT_DEFINITIONS]
        runs = await self._store.list_recent_runs(
            user_id=user_id, automation_ids=ids, since=now - timedelta(days=8)
        )
        automations = {
            a.id: a for a in await self._store.list_automations(user_id=user_id)
        }
        feeds = {
            d.key: project_insight_feed(
                user_id=user_id,
                kind=d.key,
                runs=runs,
                timezone=timezone_name,
                now=now,
                automation_status=str(automations[d.automation_id(user_id)].status)
                if d.automation_id(user_id) in automations
                else None,
            )
            for d in INSIGHT_DEFINITIONS
        }
        return OverviewInsights(timezone=timezone_name, **feeds)

    async def list_automations(self, *, user_id: str) -> list[Automation]:
        automations = await self._store.list_automations(user_id=user_id)
        return [
            self._normalized_automation(item)
            for item in automations
            if item.kind == "user"
        ]

    @staticmethod
    def _normalized_automation(item: Automation) -> Automation:
        return replace(
            item, meta=_normalize_automation_meta(item.meta, fallback_seed=str(item.id))
        )

    async def automation_page(
        self,
        *,
        user_id: str,
        query: str,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ):
        rows, total, more = await self._store.automation_page(
            user_id=user_id, query=query, after=after, limit=limit
        )
        return [self._normalized_automation(item) for item in rows], total, more

    async def run_page(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ):
        await self.get_automation(user_id=user_id, automation_id=automation_id)
        rows, total, more = await self._store.run_page(
            user_id=user_id, automation_id=automation_id, after=after, limit=limit
        )
        return await self._with_read_states(user_id=user_id, runs=rows), total, more

    async def get_automation(self, *, user_id: str, automation_id: UUID) -> Automation:
        automation = await self._store.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        if automation is None:
            raise AutomationNotFoundError(str(automation_id))
        return self._normalized_automation(automation)

    async def rebase_user_timezone(
        self,
        *,
        user_id: str,
        timezone_name: str,
    ) -> list[Automation]:
        """Refresh every persisted schedule projection from the user profile.

        ``triggers[*].schedule.timezone`` and ``next_run_at`` are scheduler
        projections. The profile remains the only user-editable timezone source.
        """
        now = self._clock().astimezone(timezone.utc)
        updated: list[Automation] = []
        for automation in await self._store.list_automations(user_id=user_id):
            triggers = apply_schedule_timezone(
                automation.triggers,
                timezone=timezone_name,
            )
            if triggers == automation.triggers:
                continue
            next_run_at = automation.next_run_at
            if automation.status == AutomationStatus.ACTIVE:
                next_run_at = compute_next_schedule_match(triggers, after=now)
            updated.append(
                await self._update_definition(
                    replace(
                        automation,
                        triggers=triggers,
                        next_run_at=next_run_at,
                        event_cursor_at=now,
                        version=automation.version + 1,
                        updated_at=now,
                    ),
                    expected_version=automation.version,
                    cancel_queued=True,
                )
            )
        return updated

    async def pause_automation(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        reason: str = "manual",
    ) -> Automation:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        now = self._clock().astimezone(timezone.utc)
        return await self._update_definition(
            replace(
                automation,
                status=AutomationStatus.PAUSED,
                next_run_at=None,
                pause_reason=reason,
                event_cursor_at=now,
                version=automation.version + 1,
                updated_at=now,
            ),
            expected_version=automation.version,
            cancel_queued=True,
        )

    async def update_automation(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        changes: Mapping[str, Any],
    ) -> Automation:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        now = self._clock().astimezone(timezone.utc)
        triggers = automation.triggers
        next_run_at = automation.next_run_at
        if "triggers" in changes and changes["triggers"] != triggers:
            triggers = validate_trigger_expression(changes["triggers"])
            if automation.status == AutomationStatus.ACTIVE:
                next_run_at = compute_next_schedule_match(triggers, after=now)

        name = str(changes.get("name", automation.name)).strip()
        config_value = changes.get("execution_config", automation.execution_config)
        catalog = self._capability_catalog_provider()
        normalized_config = self._normalize_execution_config(
            config_value,
            catalog=catalog,
        )
        instruction = validate_automation_instruction(
            str(changes.get("instruction", automation.instruction)),
            capability_names=catalog.instruction_names,
        )
        if not name:
            raise ValueError("name is required")
        grants = (
            _reconcile_automation_grants(
                catalog,
                enabled_names=normalized_config["enabled_tool_names"],
                existing_grants=automation.grants,
                user_id=user_id,
            )
            if "execution_config" in changes
            else automation.grants
        )
        if "grants" in changes:
            supplied_grants = catalog.normalize_grants(
                changes["grants"],
                enabled_names=normalized_config["enabled_tool_names"],
            )
            if supplied_grants != grants:
                raise ValueError(
                    "Automation grants are derived from enabled_tool_names"
                )
        meta = (
            _normalize_automation_meta(
                changes.get("meta"),
                fallback_seed=str(automation.id),
            )
            if "meta" in changes
            else automation.meta
        )
        updated = await self._update_definition(
            replace(
                automation,
                name=name,
                instruction=instruction,
                triggers=triggers,
                meta=meta,
                execution_config=normalized_config,
                grants=grants,
                next_run_at=next_run_at,
                event_cursor_at=now,
                version=automation.version + 1,
                updated_at=now,
            ),
            expected_version=automation.version,
            cancel_queued=True,
        )
        if self._memory_store is not None and name != automation.name:
            await asyncio.to_thread(
                self._memory_store.rename,
                automation_id=updated.id,
                name=updated.name,
            )
        return updated

    async def delete_automation(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> None:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        now = self._clock().astimezone(timezone.utc)
        deleted = await self._store.delete_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        if not deleted:
            raise AutomationNotFoundError(str(automation_id))
        if self._memory_store is not None:
            try:
                await asyncio.to_thread(
                    self._memory_store.archive_deleted,
                    automation_id=automation.id,
                    name=automation.name,
                    occurred_at=now,
                )
            except Exception:
                logger.exception(
                    "automation_memory_archive_failed",
                    automation_id=str(automation.id),
                )

    async def get_memory(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> str:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        if self._memory_store is None:
            raise AutomationConflictError("Automation memory is unavailable")
        return await asyncio.to_thread(
            self._memory_store.read,
            automation_id=automation.id,
            name=automation.name,
        )

    async def reset_memory(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> str:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        if self._memory_store is None:
            raise AutomationConflictError("Automation memory is unavailable")
        occurred_at = self._clock().astimezone(timezone.utc)
        content = await asyncio.to_thread(
            self._memory_store.reset,
            automation_id=automation.id,
            name=automation.name,
            occurred_at=occurred_at,
        )
        touched = await self._store.touch_projection(
            user_id=automation.user_id,
            automation_id=automation.id,
            updated_at=occurred_at,
        )
        if not touched:
            raise AutomationNotFoundError(str(automation.id))
        return content

    async def resume_automation(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> Automation:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        try:
            normalized_config = self._normalize_execution_config(
                automation.execution_config,
                catalog=self._capability_catalog_provider(),
            )
        except AutomationModelConfigurationError as exc:
            raise AutomationConflictError(
                "Automation model configuration is invalid; update it before resuming"
            ) from exc
        except AutomationCapabilityConfigurationError as exc:
            raise AutomationConflictError(
                "Automation capability configuration is invalid; "
                f"update it before resuming: {exc}"
            ) from exc
        now = self._clock().astimezone(timezone.utc)
        next_run_at = compute_next_schedule_match(automation.triggers, after=now)
        return await self._update_definition(
            replace(
                automation,
                execution_config=normalized_config,
                status=AutomationStatus.ACTIVE,
                next_run_at=next_run_at,
                consecutive_failures=0,
                pause_reason=None,
                event_cursor_at=now,
                version=automation.version + 1,
                updated_at=now,
            ),
            expected_version=automation.version,
            cancel_queued=True,
        )

    async def run_now(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> AutomationRun:
        automation = await self.get_automation(
            user_id=user_id,
            automation_id=automation_id,
        )
        if automation.status == AutomationStatus.COMPLETED:
            raise AutomationConflictError(
                "completed one-time automations cannot run again"
            )
        try:
            normalized_config = self._normalize_execution_config(
                automation.execution_config,
                catalog=self._capability_catalog_provider(),
            )
        except AutomationModelConfigurationError as exc:
            raise AutomationConflictError(
                "Automation model configuration is invalid; update it before running"
            ) from exc
        except AutomationCapabilityConfigurationError as exc:
            raise AutomationConflictError(
                "Automation capability configuration is invalid; "
                f"update it before running: {exc}"
            ) from exc
        now = self._clock().astimezone(timezone.utc)
        run_id = self._id_factory()
        queued = await self._store.enqueue_run(
            AutomationRun(
                id=run_id,
                automation_id=automation.id,
                user_id=automation.user_id,
                trigger=AutomationRunTrigger.MANUAL,
                status=AutomationRunStatus.QUEUED,
                occurrence_key=f"manual:{run_id}",
                scheduled_for=None,
                available_at=now,
                instruction_snapshot=automation.instruction,
                config_snapshot=normalized_config,
                grants_snapshot=tuple(dict(grant) for grant in automation.grants),
                definition_version=automation.version,
                created_at=now,
                updated_at=now,
            )
        )
        return queued

    async def ingest_event(self, event: AutomationDomainEvent) -> list[AutomationRun]:
        """Persist and deterministically match one domain event."""
        return await self._store.ingest_event(event)

    async def materialize_due_runs(
        self,
        *,
        now: datetime | None = None,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[AutomationRun]:
        effective_now = (now or self._clock()).astimezone(timezone.utc)
        return await self._store.materialize_due_runs(
            now=effective_now,
            user_id=user_id,
            limit=max(1, min(int(limit), 500)),
        )

    async def claim_next_run(
        self,
        *,
        worker_id: str,
        lease_expires_at: datetime,
        user_id: str | None = None,
        now: datetime | None = None,
    ) -> ClaimedAutomationRun | None:
        effective_now = (now or self._clock()).astimezone(timezone.utc)
        claimed = await self._store.claim_next_run(
            now=effective_now,
            lease_expires_at=lease_expires_at.astimezone(timezone.utc),
            worker_id=worker_id,
            user_id=user_id,
        )
        return claimed

    async def list_runnable_user_ids(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> list[str]:
        return await self._store.list_runnable_user_ids(
            now=(now or self._clock()).astimezone(timezone.utc),
            limit=max(1, min(int(limit), 1000)),
        )

    async def recover_expired_leases(
        self,
        *,
        now: datetime | None = None,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[AutomationRun]:
        return await self._store.recover_expired_leases(
            now=(now or self._clock()).astimezone(timezone.utc),
            user_id=user_id,
            limit=max(1, min(int(limit), 500)),
        )

    async def heartbeat_attempt(
        self,
        *,
        chat_run_id: str,
        worker_id: str,
        lease_expires_at: datetime,
        now: datetime | None = None,
    ) -> bool:
        return await self._store.heartbeat_attempt(
            chat_run_id=chat_run_id,
            worker_id=worker_id,
            now=(now or self._clock()).astimezone(timezone.utc),
            lease_expires_at=lease_expires_at.astimezone(timezone.utc),
        )

    async def touch_attempt(
        self,
        *,
        chat_run_id: str,
        lease_expires_at: datetime,
        now: datetime | None = None,
    ) -> bool:
        return await self._store.touch_attempt(
            chat_run_id=chat_run_id,
            now=(now or self._clock()).astimezone(timezone.utc),
            lease_expires_at=lease_expires_at.astimezone(timezone.utc),
        )

    async def list_runs(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        run_id: UUID | None = None,
    ) -> list[AutomationRun]:
        await self.get_automation(user_id=user_id, automation_id=automation_id)
        runs = await self._store.list_runs(
            user_id=user_id,
            automation_id=automation_id,
            **({"run_id": run_id} if run_id is not None else {}),
        )
        return await self._with_read_states(user_id=user_id, runs=runs)

    async def read_overview(
        self, *, user_id: str
    ) -> tuple[list[Automation], list[AutomationRun]]:
        automations = await self.list_automations(user_id=user_id)
        runs = await self._store.list_overview_runs(
            user_id=user_id,
            automation_ids=[automation.id for automation in automations],
        )
        return automations, await self._with_read_states(user_id=user_id, runs=runs)

    async def _with_read_states(
        self, *, user_id: str, runs: list[AutomationRun]
    ) -> list[AutomationRun]:
        if self._session_read_store is None:
            raise RuntimeError("Session read state unavailable")
        session_ids = [run.attempts[-1].session_id for run in runs if run.attempts]
        states = await self._session_read_store.get_states(session_ids, user_id=user_id)
        return [
            replace(
                run,
                read_state=states.get(run.attempts[-1].session_id)
                if run.attempts
                else None,
            )
            for run in runs
        ]

    async def unread_counts(self, *, user_id: str) -> dict[UUID, int]:
        if self._session_read_store is None:
            raise RuntimeError("Session read state unavailable")
        sessions = await self._store.list_run_sessions(user_id=user_id)
        states = await self._session_read_store.get_states(
            [session_id for _, session_id in sessions], user_id=user_id
        )
        counts: dict[UUID, int] = {}
        for automation_id, session_id in sessions:
            state = states.get(session_id)
            if state is not None and state.is_unread:
                counts[automation_id] = counts.get(automation_id, 0) + 1
        return counts

    async def complete_attempt(
        self,
        *,
        chat_run_id: str,
        now: datetime | None = None,
        result: AutomationRunResult | None = None,
    ) -> AutomationRun:
        effective_now = (now or self._clock()).astimezone(timezone.utc)
        context = await self._store.get_attempt_context(chat_run_id=chat_run_id)
        if context is None:
            raise AutomationNotFoundError(chat_run_id)
        if context.attempt.status.value not in {"running", "needs_approval"}:
            completed = await self._store.complete_attempt(
                chat_run_id=chat_run_id,
                now=effective_now,
                result=result,
            )
            if completed is None:
                raise AutomationNotFoundError(chat_run_id)
            return completed
        if self._memory_store is None:
            completed = await self._store.complete_attempt(
                chat_run_id=chat_run_id,
                now=effective_now,
                result=result,
            )
            if completed is None:
                raise AutomationNotFoundError(chat_run_id)
            return completed
        bullets = context.attempt.pending_memory_bullets
        if not bullets:
            error = "Automation completed without the required memory update"
            completed = await self._store.complete_attempt(
                chat_run_id=chat_run_id,
                now=effective_now,
                result=result,
                memory_status=AutomationMemoryStatus.FAILED,
                memory_error=error,
            )
            if completed is None:
                raise AutomationNotFoundError(chat_run_id)
            return completed
        try:
            if self._memory_store is None:
                raise RuntimeError("Automation memory is unavailable")
            await asyncio.to_thread(
                self._memory_store.append_entry,
                automation_id=context.automation.id,
                name=context.automation.name,
                attempt_id=context.attempt.id,
                bullets=bullets,
                occurred_at=effective_now,
            )
        except Exception as exc:
            error = f"Automation memory finalization failed: {exc}"
            completed = await self._store.complete_attempt(
                chat_run_id=chat_run_id,
                now=effective_now,
                result=result,
                memory_status=AutomationMemoryStatus.FAILED,
                memory_error=error,
            )
            if completed is None:
                raise AutomationNotFoundError(chat_run_id) from exc
            return completed
        completed = await self._store.complete_attempt(
            chat_run_id=chat_run_id,
            now=effective_now,
            result=result,
        )
        if completed is None:
            raise AutomationNotFoundError(chat_run_id)
        return completed

    async def stage_memory_update(
        self,
        *,
        chat_run_id: str,
        bullets: Sequence[str],
        now: datetime | None = None,
    ) -> AutomationRunAttempt:
        normalized = tuple(
            " ".join(str(item).strip().split()) for item in bullets if str(item).strip()
        )
        if not normalized:
            raise ValueError("at least one memory bullet is required")
        if len(normalized) > 50 or sum(len(item) for item in normalized) > 20_000:
            raise ValueError("memory update is too large")
        attempt = await self._store.stage_memory_update(
            chat_run_id=chat_run_id,
            bullets=normalized,
            now=(now or self._clock()).astimezone(timezone.utc),
        )
        if attempt is None:
            raise AutomationNotFoundError(chat_run_id)
        return attempt

    async def fail_attempt(
        self,
        *,
        chat_run_id: str,
        error: str,
        now: datetime | None = None,
        retryable: bool = True,
    ) -> AutomationRun:
        effective_now = (now or self._clock()).astimezone(timezone.utc)
        context = await self._store.get_attempt_context(chat_run_id=chat_run_id)
        memory_status: AutomationMemoryStatus | None = None
        memory_error: str | None = None
        effective_retryable = retryable
        if (
            self._memory_store is not None
            and context is not None
            and context.attempt.status.value
            in {
                "running",
                "needs_approval",
            }
        ):
            try:
                await asyncio.to_thread(
                    self._memory_store.append_entry,
                    automation_id=context.automation.id,
                    name=context.automation.name,
                    attempt_id=context.attempt.id,
                    bullets=[
                        f"Attempt {context.attempt.attempt_no} failed: "
                        f"{error.strip() or 'Automation attempt failed'}"
                    ],
                    occurred_at=effective_now,
                )
                memory_status = AutomationMemoryStatus.APPENDED
            except Exception as exc:
                memory_status = AutomationMemoryStatus.FAILED
                memory_error = str(exc)
                effective_retryable = False
        failed = await self._store.fail_attempt(
            chat_run_id=chat_run_id,
            error=error.strip() or "Automation attempt failed",
            now=effective_now,
            retryable=effective_retryable,
            memory_status=memory_status,
            memory_error=memory_error,
        )
        if failed is None:
            raise AutomationNotFoundError(chat_run_id)
        return failed

    async def mark_needs_approval(
        self,
        *,
        chat_run_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> AutomationRun:
        run = await self._store.mark_needs_approval(
            chat_run_id=chat_run_id,
            reason=reason.strip() or "tool permission required",
            now=(now or self._clock()).astimezone(timezone.utc),
        )
        if run is None:
            raise AutomationNotFoundError(chat_run_id)
        return run

    async def handle_chat_runtime_event(
        self,
        *,
        chat_run_id: str,
        event_type: str,
        error: str | None = None,
        retryable: bool = False,
        result: AutomationRunResult | None = None,
        now: datetime | None = None,
    ) -> AutomationRun | None:
        normalized = event_type.strip().lower()
        if normalized == "run_completed":
            if result is None:
                raise ValueError("run_completed requires a verified Automation result")
            return await self.complete_attempt(
                chat_run_id=chat_run_id,
                now=now,
                result=result,
            )
        if normalized == "run_failed":
            return await self.fail_attempt(
                chat_run_id=chat_run_id,
                error=error or "chat run failed",
                retryable=retryable,
                now=now,
            )
        if normalized == "tool_permission_request":
            return await self.mark_needs_approval(
                chat_run_id=chat_run_id,
                reason=error or "tool permission required",
                now=now,
            )
        return None
