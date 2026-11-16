from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from hashlib import sha256
from typing import Any

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.capabilities import normalize_automation_grants
from vestry.config import get_settings
from vestry.ledger.business_date import (
    DEFAULT_LEDGER_TIMEZONE,
    actor_timezone_scope,
    business_date_scope,
    ledger_business_date,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tools_automation import AUTOMATION_FINALIZE_TOOL_NAME
from vestry.runtime.contracts import JsonValue
from vestry.runtime.json_types import (
    freeze_json_object,
    thaw_json_object,
    thaw_json_value,
)
from vestry.runtime.loop.models import TurnRequest
from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.skills.constants import SKILL_TOOL_NAME
from vestry.runtime.skills.context import skill_invocation_scope

_PROVIDER_METADATA_KEYS = frozenset(
    {
        "provider",
        "provider_model",
    }
)
_AUTOMATION_WEB_TOOL_NAMES = ("web_search", "web_fetch")
TURN_RESUME_SCHEMA_VERSION = 2


def _normalize_optional_str(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _normalize_bool(value: object) -> bool:
    return value is True


def _sanitize_chat_mentions(
    mentions: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, JsonValue], ...]:
    out: list[dict[str, JsonValue]] = []
    if mentions is None:
        return ()
    for raw in mentions:
        if not isinstance(raw, Mapping):
            continue
        mention_type = raw.get("type")
        if mention_type not in {"account", "plugin"}:
            continue
        mention_id = _normalize_optional_str(raw.get("id"))
        label_snapshot = _normalize_optional_str(raw.get("label_snapshot"))
        if mention_id is None or label_snapshot is None:
            continue
        mention: dict[str, JsonValue] = {
            "type": mention_type,
            "id": mention_id,
            "label_snapshot": label_snapshot,
        }
        if mention_type == "plugin":
            skill_ids = _coerce_string_tuple(raw.get("skill_ids"))
            plugin_namespace = _normalize_optional_str(raw.get("plugin_namespace"))
            if not skill_ids and plugin_namespace is None:
                continue
            if skill_ids:
                mention["skill_ids"] = list(skill_ids)
            if plugin_namespace:
                mention["plugin_namespace"] = plugin_namespace
            out.append(mention)
            continue
        for key in (
            "account_type",
            "currency_code",
            "card_network",
            "card_last4",
            "system_purpose",
            "managed_by_goal_id",
        ):
            value = _normalize_optional_str(raw.get(key))
            if value is not None:
                mention[key] = value
        mention["is_system"] = _normalize_bool(raw.get("is_system"))
        out.append(mention)
    return tuple(out)


def _sanitize_chat_input_items(
    items: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, JsonValue], ...]:
    """Retain only admitted Codex-shaped user input for execution and resume."""

    if items is None:
        return ()
    out: list[dict[str, JsonValue]] = []
    for raw in items:
        if not isinstance(raw, Mapping):
            continue
        item_type = raw.get("type")
        if item_type == "text":
            text = raw.get("text")
            if isinstance(text, str):
                out.append({"type": "text", "text": text})
            continue
        if item_type == "mention":
            name = raw.get("name")
            path = raw.get("path")
            if isinstance(name, str) and isinstance(path, str):
                out.append({"type": "mention", "name": name, "path": path})
            continue
        if item_type == "image":
            detail = raw.get("detail", "high")
            if detail in {"auto", "low", "high", "original"}:
                image: dict[str, JsonValue] = {
                    "type": "image",
                    "detail": detail,
                }
                for key in (
                    "id",
                    "name",
                    "sourceId",
                    "relativePath",
                    "mediaType",
                    "sha256",
                    "byteLength",
                    "contentHref",
                ):
                    value = raw.get(key)
                    if isinstance(value, (str, int)):
                        image[key] = value
                if all(
                    key in image
                    for key in (
                        "id",
                        "name",
                        "mediaType",
                        "sourceId",
                        "relativePath",
                        "sha256",
                        "byteLength",
                        "contentHref",
                    )
                ):
                    out.append(image)
            continue
        if item_type == "file":
            file_item: dict[str, JsonValue] = {"type": "file"}
            for key in (
                "id",
                "name",
                "mediaType",
                "sourceId",
                "relativePath",
                "sha256",
                "byteLength",
                "contentHref",
            ):
                value = raw.get(key)
                if isinstance(value, (str, int)):
                    file_item[key] = value
            if isinstance(raw.get("table"), dict):
                file_item["table"] = raw["table"]
            if all(
                key in file_item
                for key in (
                    "id",
                    "name",
                    "mediaType",
                    "sourceId",
                    "relativePath",
                    "sha256",
                    "byteLength",
                    "contentHref",
                )
            ):
                out.append(file_item)
    return tuple(out)


def _mentioned_account_ids(
    mentions: Iterable[Mapping[str, object]],
) -> tuple[str, ...]:
    seen: set[str] = set()
    ids: list[str] = []
    for mention in mentions:
        if mention.get("type") != "account":
            continue
        account_id = _normalize_optional_str(mention.get("id"))
        if account_id is None or account_id in seen:
            continue
        seen.add(account_id)
        ids.append(account_id)
    return tuple(ids)


def _coerce_string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    seen: set[str] = set()
    out: list[str] = []
    for item in value:
        normalized = _normalize_optional_str(item)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        out.append(normalized)
    return tuple(out)


def _coerce_json_object(value: object) -> dict[str, JsonValue] | None:
    if not isinstance(value, Mapping):
        return None
    return thaw_json_object(freeze_json_object(value))


def _provider_to_str(provider: ProviderName | str | None) -> str | None:
    if isinstance(provider, ProviderName):
        return provider.value
    return _normalize_optional_str(provider)


def _required_provider(provider: ProviderName | str | None) -> str:
    raw = _provider_to_str(provider)
    if raw is None:
        raise ValueError("turn provider must not be blank")
    try:
        return ProviderName(raw.lower()).value
    except ValueError as exc:
        supported = ", ".join(candidate.value for candidate in ProviderName)
        raise ValueError(
            f"unsupported turn provider {raw!r}; supported providers: {supported}"
        ) from exc


def _resolve_business_date(value: object, *, timezone_name: str) -> str:
    if value is None:
        return ledger_business_date(tz=timezone_name).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return date.fromisoformat(value.strip()).isoformat()
    raise ValueError("business_date must use YYYY-MM-DD")


@dataclass(frozen=True, slots=True)
class TurnContextSnapshot:
    run_id: str
    query: str
    provider: str
    business_date: str
    provider_model: str | None = None
    provider_options: dict[str, JsonValue] | None = None
    session_id: str | None = None
    actor: str | None = None
    user_id: str | None = None
    timezone: str | None = None
    surface: str | None = None
    current_route: str | None = None
    active_ledger_id: str | None = None
    mentions: tuple[dict[str, JsonValue], ...] = ()
    input_items: tuple[dict[str, JsonValue], ...] = ()
    mentioned_account_ids: tuple[str, ...] = ()
    web_search_enabled: bool = False
    tool_runtime_state: dict[str, JsonValue] | None = None
    tool_permission_resume: dict[str, JsonValue] | None = None
    intent_resume: dict[str, JsonValue] | None = None
    include_web_search_enabled: bool = False
    include_provider_in_metadata: bool = False
    metadata_provider: str | None = None
    metadata_keys: frozenset[str] | None = None
    extra_metadata: dict[str, JsonValue] = field(default_factory=dict)

    def work_activity_instance_id(self) -> str:
        """Return a stable, non-sensitive id for this turn execution frontier.

        A single user intent can enter the loop more than once after a tool
        permission or durable-intent recovery.  The public activity timeline
        must update started/completed events within one entry while preserving
        later frontier executions as distinct entries.
        """

        scope = "initial"
        identity: object = self.extra_metadata.get("intent_lease_id")
        if self.tool_permission_resume is not None:
            scope = "permission"
            identity = self.tool_permission_resume.get("call_id") or identity
        elif self.intent_resume is not None:
            scope = f"frontier-{self.intent_resume.get('frontier_index', 0)}"
            identity = self.intent_resume.get("lease_id") or identity
        if not isinstance(identity, str) or not identity.strip():
            return scope
        digest = sha256(identity.strip().encode("utf-8")).hexdigest()[:12]
        return f"{scope}-{digest}"

    def work_activity_item_id(
        self,
        activity_key: str,
        *,
        instance_key: str | None = None,
    ) -> str:
        normalized_key = activity_key.strip().replace("_", "-")
        if not normalized_key:
            raise ValueError("work activity key must not be blank")
        item_id = (
            f"work:{self.run_id}:{self.work_activity_instance_id()}:{normalized_key}"
        )
        if instance_key is None:
            return item_id
        normalized_instance = instance_key.strip()
        if not normalized_instance:
            raise ValueError("work activity instance key must not be blank")
        digest = sha256(normalized_instance.encode("utf-8")).hexdigest()[:12]
        return f"{item_id}:{digest}"

    def context_compaction_item_id(self, window_id: str) -> str:
        """Return the stable public identity for one compaction window."""

        normalized_window_id = window_id.strip()
        if not normalized_window_id:
            raise ValueError("Context compaction window_id must not be blank")
        return f"context-compaction:{self.run_id}:{normalized_window_id}"

    @classmethod
    def from_chat_stream(
        cls,
        *,
        run_id: str,
        query: str,
        session_id: str,
        provider: ProviderName | str,
        provider_model: str | None,
        actor: str,
        provider_options: Mapping[str, Any] | None = None,
        user_id: str | None = None,
        timezone: str | None = None,
        business_date: date | str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: Iterable[Mapping[str, Any]] | None = None,
        input_items: Iterable[Mapping[str, Any]] | None = None,
        surface: str = "agents.ws.turn_start",
        tool_runtime_state: Mapping[str, Any] | None = None,
        extra_metadata: Mapping[str, Any] | None = None,
    ) -> TurnContextSnapshot:
        sanitized_mentions = _sanitize_chat_mentions(mentions)
        normalized_timezone = _normalize_optional_str(timezone) or (
            DEFAULT_LEDGER_TIMEZONE
        )
        return cls(
            run_id=run_id,
            query=query,
            provider=_required_provider(provider),
            business_date=_resolve_business_date(
                business_date,
                timezone_name=normalized_timezone,
            ),
            provider_model=_normalize_optional_str(provider_model),
            provider_options=_coerce_json_object(provider_options),
            session_id=session_id,
            actor=actor,
            user_id=user_id or actor,
            timezone=normalized_timezone,
            surface=surface,
            current_route=_normalize_optional_str(current_route),
            active_ledger_id=_normalize_optional_str(active_ledger_id),
            mentions=sanitized_mentions,
            input_items=_sanitize_chat_input_items(input_items),
            mentioned_account_ids=_mentioned_account_ids(sanitized_mentions),
            web_search_enabled=bool(enable_web_search),
            tool_runtime_state=_coerce_json_object(tool_runtime_state),
            extra_metadata=_coerce_json_object(extra_metadata) or {},
            include_web_search_enabled=True,
        )

    @classmethod
    def from_resume_snapshot(
        cls,
        *,
        run_id: str,
        query: str,
        session_id: str,
        provider: ProviderName | str,
        provider_model: str | None,
        actor: str,
        user_id: str | None = None,
        surface: str = "agents.ws.tool_permission",
        tool_runtime_state: Mapping[str, Any] | None = None,
        tool_permission_resume: Mapping[str, Any] | None = None,
        intent_resume: Mapping[str, Any] | None = None,
        extra_metadata: Mapping[str, Any] | None = None,
    ) -> TurnContextSnapshot:
        if tool_permission_resume is not None and intent_resume is not None:
            raise ValueError("resume snapshot accepts one continuation payload")
        snapshot = _coerce_json_object(extra_metadata) or {}
        if snapshot.get("turn_resume_schema_version") != TURN_RESUME_SCHEMA_VERSION:
            raise ValueError("resume requires the current turn resume schema")
        restored = cls.from_turn_request(
            TurnRequest(
                run_id=run_id,
                query=query,
                provider=_required_provider(provider),
                provider_model=_normalize_optional_str(provider_model),
                session_id=session_id,
                metadata=snapshot,
            )
        )
        # Durable snapshots are data, never authority.  Identity and provider
        # routing come from the authenticated continuation request / pending
        # row key; the snapshot restores the rest of the original turn shape.
        return replace(
            restored,
            run_id=run_id,
            query=query,
            provider=_required_provider(provider),
            provider_model=_normalize_optional_str(provider_model),
            session_id=session_id,
            actor=actor,
            user_id=user_id or actor,
            surface=restored.surface or surface,
            tool_runtime_state=(
                _coerce_json_object(tool_runtime_state)
                if tool_runtime_state is not None
                else restored.tool_runtime_state
            ),
            tool_permission_resume=_coerce_json_object(tool_permission_resume),
            intent_resume=_coerce_json_object(intent_resume),
            include_provider_in_metadata=True,
            metadata_provider=_required_provider(provider),
            metadata_keys=None,
        )

    @classmethod
    def from_turn_request(cls, request: TurnRequest) -> TurnContextSnapshot:
        metadata = thaw_json_object(request.metadata)
        resume_schema = metadata.get("turn_resume_schema_version")
        if resume_schema is not None and resume_schema != TURN_RESUME_SCHEMA_VERSION:
            raise ValueError(f"unsupported turn resume schema: {resume_schema!r}")
        timezone_name = _normalize_optional_str(metadata.get("timezone")) or (
            DEFAULT_LEDGER_TIMEZONE
        )
        if resume_schema is not None and metadata.get("business_date") is None:
            raise ValueError("turn resume snapshot is missing business_date")
        if resume_schema is not None and metadata.get("timezone") is None:
            raise ValueError("turn resume snapshot is missing timezone")
        raw_mentions = metadata.get("mentions")
        sanitized_mentions = (
            _sanitize_chat_mentions(raw_mentions)
            if isinstance(raw_mentions, (list, tuple))
            else ()
        )
        mentioned_account_ids = _coerce_string_tuple(
            metadata.get("mentioned_account_ids")
        ) or _mentioned_account_ids(sanitized_mentions)
        raw_input_items = metadata.get("input_items")
        sanitized_input_items = (
            _sanitize_chat_input_items(raw_input_items)
            if isinstance(raw_input_items, (list, tuple))
            else ()
        )
        known_keys = {
            "session_id",
            "actor",
            "user_id",
            "surface",
            "provider",
            "provider_options",
            "timezone",
            "business_date",
            "current_route",
            "active_ledger_id",
            "mentions",
            "input_items",
            "mentioned_account_ids",
            "web_search_enabled",
            "tool_runtime_state",
            "tool_permission_resume",
            "intent_resume",
            "turn_resume_schema_version",
            "provider_model",
            "original_query",
        }
        extra_metadata = {
            key: value for key, value in metadata.items() if key not in known_keys
        }
        metadata_provider = _provider_to_str(metadata.get("provider"))
        return cls(
            run_id=request.run_id,
            query=request.query,
            provider=_required_provider(request.provider),
            business_date=_resolve_business_date(
                metadata.get("business_date"),
                timezone_name=timezone_name,
            ),
            provider_model=request.provider_model,
            provider_options=_coerce_json_object(metadata.get("provider_options")),
            session_id=_normalize_optional_str(metadata.get("session_id"))
            or request.session_id,
            actor=_normalize_optional_str(metadata.get("actor")),
            # Fall back to ``actor`` when ``user_id`` is absent, mirroring
            # ``from_chat_stream``. ``install_runtime_scopes`` derives the whole
            # run's ``ledger_owner_scope`` from ``user_id``; a None here would
            # collapse tenancy to the first-created ledger (cross-user leak).
            user_id=_normalize_optional_str(metadata.get("user_id"))
            or _normalize_optional_str(metadata.get("actor")),
            timezone=timezone_name,
            surface=_normalize_optional_str(metadata.get("surface")),
            current_route=_normalize_optional_str(metadata.get("current_route")),
            active_ledger_id=_normalize_optional_str(metadata.get("active_ledger_id")),
            mentions=sanitized_mentions,
            input_items=sanitized_input_items,
            mentioned_account_ids=mentioned_account_ids,
            web_search_enabled=_normalize_bool(metadata.get("web_search_enabled")),
            tool_runtime_state=_coerce_json_object(metadata.get("tool_runtime_state")),
            tool_permission_resume=_coerce_json_object(
                metadata.get("tool_permission_resume")
            ),
            intent_resume=_coerce_json_object(metadata.get("intent_resume")),
            include_web_search_enabled="web_search_enabled" in metadata,
            include_provider_in_metadata=metadata_provider is not None,
            metadata_provider=metadata_provider,
            metadata_keys=frozenset(metadata.keys()),
            extra_metadata=extra_metadata,
        )

    def with_tool_permission_resume(
        self,
        payload: Mapping[str, Any],
        *,
        tool_runtime_state: Mapping[str, Any] | None = None,
    ) -> TurnContextSnapshot:
        return replace(
            self,
            tool_runtime_state=_coerce_json_object(tool_runtime_state)
            if tool_runtime_state is not None
            else self.tool_runtime_state,
            tool_permission_resume=_coerce_json_object(payload),
            include_provider_in_metadata=True,
            metadata_provider=self.metadata_provider or self.provider,
            metadata_keys=None,
        )

    def _context_metadata(self) -> dict[str, JsonValue]:
        """Project turn context without embedding its execution continuation."""
        metadata: dict[str, JsonValue] = dict(self.extra_metadata)
        self._set_if_present(metadata, "session_id", self.session_id)
        self._set_if_present(metadata, "actor", self.actor)
        self._set_if_present(metadata, "user_id", self.user_id)
        self._set_if_present(metadata, "surface", self.surface)
        metadata["timezone"] = self.timezone or DEFAULT_LEDGER_TIMEZONE
        metadata["business_date"] = self.business_date
        if self.include_provider_in_metadata:
            self._set_if_present(
                metadata,
                "provider",
                self.metadata_provider or self.provider,
            )
        if self.provider_options and self._metadata_key_allowed("provider_options"):
            metadata["provider_options"] = dict(self.provider_options)
        if self.mentions and self._metadata_key_allowed("mentions"):
            metadata["mentions"] = [dict(mention) for mention in self.mentions]
        if self.input_items and self._metadata_key_allowed("input_items"):
            metadata["input_items"] = [dict(item) for item in self.input_items]
        if self.mentioned_account_ids and self._metadata_key_allowed(
            "mentioned_account_ids"
        ):
            metadata["mentioned_account_ids"] = list(self.mentioned_account_ids)
        self._set_if_present(metadata, "current_route", self.current_route)
        self._set_if_present(metadata, "active_ledger_id", self.active_ledger_id)
        if self.include_web_search_enabled:
            metadata["web_search_enabled"] = self.web_search_enabled
        if self.tool_runtime_state is not None:
            metadata["tool_runtime_state"] = thaw_json_value(self.tool_runtime_state)
        return metadata

    def to_metadata(self) -> dict[str, JsonValue]:
        """Project the current in-process request, including its continuation."""
        metadata = self._context_metadata()
        if self.tool_permission_resume is not None:
            metadata["tool_permission_resume"] = thaw_json_value(
                self.tool_permission_resume
            )
        if self.intent_resume is not None:
            metadata["intent_resume"] = thaw_json_value(self.intent_resume)
        return metadata

    def to_turn_request(self) -> TurnRequest:
        return TurnRequest(
            run_id=self.run_id,
            query=self.query,
            provider=self.provider,
            provider_model=self.provider_model,
            session_id=self.session_id,
            metadata=self.to_metadata(),
        )

    def to_resume_snapshot(self) -> dict[str, JsonValue]:
        """Serialize context; the checkpoint owns continuation state separately."""

        snapshot = self._context_metadata()
        snapshot["turn_resume_schema_version"] = TURN_RESUME_SCHEMA_VERSION
        snapshot["provider"] = self.provider
        if self.provider_model is not None:
            snapshot["provider_model"] = self.provider_model
        snapshot["original_query"] = self.query
        return snapshot

    def to_provider_metadata(
        self,
        *,
        provider: str | None = None,
        include_original_query: bool = True,
    ) -> dict[str, str]:
        metadata = {
            key: value
            for key, value in self._context_metadata().items()
            if isinstance(value, str) and key not in _PROVIDER_METADATA_KEYS
        }
        metadata.setdefault("surface", "chat")
        metadata["provider"] = provider or self.provider
        if include_original_query:
            metadata.setdefault("original_query", self.query)
        return metadata

    def allowed_skill_ids_for_turn(self) -> tuple[str, ...] | None:
        """Return the structurally callable Skill ids for this turn.

        Ordinary chat remains open to the visible catalog. Onboarding exposes no
        Skill tool, while an Automation can load only its immutable assigned set.
        """

        is_onboarding_route = (
            isinstance(self.current_route, str)
            and self.current_route.strip().rstrip("/") == "/onboarding"
        )
        if is_onboarding_route:
            return ()
        automation_id = _normalize_optional_str(
            self.extra_metadata.get("automation_id")
        )
        if automation_id is not None:
            return tuple(dict.fromkeys(self.automation_skill_ids()))
        return None

    def tool_pool_request(
        self,
    ) -> ToolPoolRequest:
        automation_id = _normalize_optional_str(
            self.extra_metadata.get("automation_id")
        )
        financial_mission = get_settings().financial_missions_enabled and (
            self.extra_metadata.get("financial_mission_mode") == "required"
            or self.extra_metadata.get("turn_execution_kind") == "financial_mission"
        )
        if automation_id is not None and financial_mission:
            raise ValueError(
                "a turn cannot be both an Automation and a Financial Mission"
            )
        enabled_tool_names = _coerce_string_tuple(
            self.extra_metadata.get("automation_enabled_tool_names")
        )
        enabled_tool_names = tuple(dict.fromkeys(enabled_tool_names))
        if automation_id is not None:
            system_tool_names: list[str] = list(enabled_tool_names)
            system_tool_names.append(AUTOMATION_FINALIZE_TOOL_NAME)
            if self.automation_skill_ids():
                system_tool_names.append(SKILL_TOOL_NAME)
            if self.web_search_enabled:
                system_tool_names.extend(_AUTOMATION_WEB_TOOL_NAMES)
            enabled_tool_names = tuple(dict.fromkeys(system_tool_names))
        raw_grants = self.extra_metadata.get("automation_grants")
        grants = (
            normalize_automation_grants(
                tuple(dict(item) for item in raw_grants if isinstance(item, Mapping))
            )
            if isinstance(raw_grants, (list, tuple))
            else ()
        )
        return ToolPoolRequest(
            provider=self.provider,
            model=self.provider_model,
            route="vestry_loop",
            mode=(
                "chat_suggestions"
                if self.surface == "chat_suggestions"
                else "automation"
                if automation_id
                else ("financial_mission" if financial_mission else "chat")
            ),
            enabled_tool_names=frozenset(enabled_tool_names),
            automation_id=automation_id,
            automation_user_id=self.user_id if automation_id else None,
            automation_grants=grants,
        )

    def automation_skill_ids(self) -> tuple[str, ...]:
        return _coerce_string_tuple(self.extra_metadata.get("automation_skill_ids"))

    def automation_trigger_evidence(self) -> tuple[EvidenceObservation, ...]:
        value = self.extra_metadata.get("automation_trigger_evidence")
        if not isinstance(value, (list, tuple)):
            return ()
        return tuple(
            EvidenceObservation.model_validate_json(
                json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            )
            for item in value
            if isinstance(item, Mapping)
        )

    def retrieval_session_id(self) -> str | None:
        return self.session_id

    @contextmanager
    def install_runtime_scopes(
        self,
        *,
        include_proposal_context: bool = False,
        model_preferences: Any | None = None,
        provider_credentials: Mapping[str, str] | None = None,
    ) -> Iterator[None]:
        from vestry.plugins.platform.runtime import get_plugin_platform
        from vestry.runtime.model_routing import preferences_scope
        from vestry.runtime.provider_credentials import provider_credentials_scope
        from vestry.runtime.skills.registry import get_skill_registry

        skill_registry = get_plugin_platform().skill_registry(
            self.actor or "anonymous",
            get_skill_registry(builtin_only=True),
            scope_id=self.active_ledger_id or "personal",
        )

        with (
            set_runtime_identity(
                user_id=self.user_id,
                session_id=self.session_id,
                run_id=self.run_id,
                automation_id=_normalize_optional_str(
                    self.extra_metadata.get("automation_id")
                ),
                automation_run_id=_normalize_optional_str(
                    self.extra_metadata.get("automation_run_id")
                ),
                automation_attempt_id=_normalize_optional_str(
                    self.extra_metadata.get("automation_attempt_id")
                ),
                active_ledger_id=self.active_ledger_id,
                provider=self.provider,
                provider_model=self.provider_model,
                model_profile_id=_normalize_optional_str(
                    self.extra_metadata.get("model_profile_id")
                ),
                current_route=self.current_route,
                suggestion_sources=(
                    frozenset(self.extra_metadata["suggestion_sources"])
                    if "suggestion_sources" in self.extra_metadata
                    else None
                ),
            ),
            skill_invocation_scope(
                actor=self.actor or "anonymous",
                allowed_skill_ids=self.allowed_skill_ids_for_turn(),
                registry=skill_registry,
            ),
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials or {}),
            ledger_owner_scope(self.user_id),
            actor_timezone_scope(self.timezone or DEFAULT_LEDGER_TIMEZONE),
            business_date_scope(date.fromisoformat(self.business_date)),
        ):
            if include_proposal_context:
                from vestry.application.services.ledger_commands.context import (
                    command_request_scope,
                )

                with command_request_scope(
                    session_id=self.session_id or "",
                    actor=self.actor or "anonymous",
                ):
                    yield
                return
            yield

    def _metadata_key_allowed(self, key: str) -> bool:
        return self.metadata_keys is None or key in self.metadata_keys

    def _set_if_present(
        self,
        metadata: dict[str, JsonValue],
        key: str,
        value: str | None,
    ) -> None:
        if not self._metadata_key_allowed(key):
            return
        normalized = _normalize_optional_str(value)
        if normalized is not None:
            metadata[key] = normalized
