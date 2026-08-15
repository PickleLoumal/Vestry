#!/usr/bin/env python3
"""Paired live old/new acceptance benchmark for the Vestry Loop migration.

This runner speaks only Vestry's public HTTP/WebSocket contracts.  It never
imports either server's runtime, so old and new deployments remain isolated.
Raw prompts, answers, bearer tokens, database DSNs, and tool arguments are not
written to the result artifacts; payloads needed for comparison are represented
by deterministic SHA-256 fingerprints.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import re
import sys
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

SCHEMA_VERSION = "vestry-loop-live-acceptance.v1"
WS_SUBPROTOCOL = "vestry.v1"
ACCOUNTING_BARRIER_CONTRACT_VERSION = "vestry.run-accounting-barrier.v1"
ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT = (
    "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
)
TERMINAL_EVENTS = frozenset({"run_completed", "run_failed"})
TEXT_FIRST_EVENTS = frozenset(
    {
        "assistant_message_delta",
        "assistant_message",
        "answer_preview_delta",
        "answer_document",
    }
)
ANSWER_BEARING_EVENTS = frozenset(
    {
        "assistant_message_delta",
        "assistant_message",
        "answer_preview_delta",
        "answer_document",
        "run_completed",
    }
)


class ConfigError(ValueError):
    """The preregistered benchmark input is incomplete or unsafe."""


class PreflightError(RuntimeError):
    """A server, credential, or optional usage store is unavailable."""


class ProtocolError(RuntimeError):
    """The live WebSocket violated the Vestry transport contract."""


JsonObject = dict[str, Any]


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_text(value: str) -> str:
    return _sha256_bytes(value.encode("utf-8"))


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _json_fingerprint(value: Any) -> str:
    return f"sha256:{_sha256_text(_canonical_json(value))}"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _require_object(value: Any, *, path: str) -> JsonObject:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ConfigError(f"{path} must be a JSON object")
    return dict(value)


def _reject_unknown(
    mapping: Mapping[str, Any], allowed: set[str], *, path: str
) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        raise ConfigError(f"{path} contains unknown fields: {', '.join(unknown)}")


def _required_text(mapping: Mapping[str, Any], key: str, *, path: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{path}.{key} must be a non-empty string")
    return value.strip()


def _optional_text(mapping: Mapping[str, Any], key: str, *, path: str) -> str | None:
    value = mapping.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{path}.{key} must be null or a non-empty string")
    return value.strip()


def _integer(
    mapping: Mapping[str, Any],
    key: str,
    *,
    path: str,
    default: int | None = None,
    minimum: int = 0,
) -> int:
    value = mapping.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"{path}.{key} must be an integer >= {minimum}")
    return value


def _number(
    mapping: Mapping[str, Any],
    key: str,
    *,
    path: str,
    default: float | None = None,
    minimum: float = 0.0,
) -> float:
    value = mapping.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{path}.{key} must be a number")
    result = float(value)
    if not math.isfinite(result) or result < minimum:
        raise ConfigError(f"{path}.{key} must be finite and >= {minimum}")
    return result


def _bool(mapping: Mapping[str, Any], key: str, *, path: str, default: bool) -> bool:
    value = mapping.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{path}.{key} must be a boolean")
    return value


def _string_tuple(
    mapping: Mapping[str, Any], key: str, *, path: str, default: Sequence[str] = ()
) -> tuple[str, ...]:
    value = mapping.get(key, list(default))
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise ConfigError(f"{path}.{key} must be a list of non-empty strings")
    return tuple(item.strip() for item in value)


def _safe_base_url(value: str, *, path: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigError(f"{path} must be an http(s) base URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ConfigError(f"{path} must not contain credentials, query, or fragment")
    clean_path = parsed.path.rstrip("/")
    return urlunsplit((parsed.scheme, parsed.netloc, clean_path, "", ""))


def _http_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _ws_url(base_url: str) -> str:
    parsed = urlsplit(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    path = f"{parsed.path.rstrip('/')}/agents/ws"
    return urlunsplit((scheme, parsed.netloc, path, "", ""))


@dataclass(frozen=True, slots=True)
class ArmConfig:
    arm_id: Literal["old", "new"]
    base_url: str
    runtime_sha: str
    runtime_semantics_sha: str
    accounting_observer_sha: str
    accounting_observer_calibration_sha256: str
    accounting_observer_calibration_iterations: int
    accounting_observer_overhead_p50_us: float
    accounting_observer_overhead_p95_us: float
    execution_audit_observer_sha: str | None
    access_token_env: str
    usage_database_dsn_env: str | None
    journal_database_dsn_env: str | None
    benchmark_user_id_env: str | None
    ledger_fixture_row_count: int
    ledger_fixture_sha256: str

    @classmethod
    def parse(cls, value: Any, *, path: str) -> ArmConfig:
        raw = _require_object(value, path=path)
        _reject_unknown(
            raw,
            {
                "id",
                "base_url",
                "runtime_sha",
                "runtime_semantics_sha",
                "accounting_observer_sha",
                "accounting_observer_calibration_sha256",
                "accounting_observer_calibration_iterations",
                "accounting_observer_overhead_p50_us",
                "accounting_observer_overhead_p95_us",
                "execution_audit_observer_sha",
                "access_token_env",
                "usage_database_dsn_env",
                "journal_database_dsn_env",
                "benchmark_user_id_env",
                "ledger_fixture_row_count",
                "ledger_fixture_sha256",
            },
            path=path,
        )
        arm_id = _required_text(raw, "id", path=path)
        if arm_id not in {"old", "new"}:
            raise ConfigError(f"{path}.id must be 'old' or 'new'")
        fixture_sha = _required_text(raw, "ledger_fixture_sha256", path=path)
        if not re.fullmatch(r"[0-9a-f]{64}", fixture_sha):
            raise ConfigError(f"{path}.ledger_fixture_sha256 must be lowercase SHA-256")
        observer_p50 = _number(raw, "accounting_observer_overhead_p50_us", path=path)
        observer_p95 = _number(raw, "accounting_observer_overhead_p95_us", path=path)
        if observer_p95 < observer_p50:
            raise ConfigError(
                f"{path}.accounting_observer_overhead_p95_us must be >= p50"
            )
        return cls(
            arm_id=arm_id,  # type: ignore[arg-type]
            base_url=_safe_base_url(
                _required_text(raw, "base_url", path=path),
                path=f"{path}.base_url",
            ),
            runtime_sha=_required_text(raw, "runtime_sha", path=path),
            runtime_semantics_sha=_required_text(
                raw, "runtime_semantics_sha", path=path
            ),
            accounting_observer_sha=_required_text(
                raw, "accounting_observer_sha", path=path
            ),
            accounting_observer_calibration_sha256=_required_text(
                raw, "accounting_observer_calibration_sha256", path=path
            ),
            accounting_observer_calibration_iterations=_integer(
                raw,
                "accounting_observer_calibration_iterations",
                path=path,
                minimum=1_000,
            ),
            accounting_observer_overhead_p50_us=observer_p50,
            accounting_observer_overhead_p95_us=observer_p95,
            execution_audit_observer_sha=_optional_text(
                raw, "execution_audit_observer_sha", path=path
            ),
            access_token_env=_required_text(raw, "access_token_env", path=path),
            usage_database_dsn_env=_optional_text(
                raw, "usage_database_dsn_env", path=path
            ),
            journal_database_dsn_env=_optional_text(
                raw, "journal_database_dsn_env", path=path
            ),
            benchmark_user_id_env=_optional_text(
                raw, "benchmark_user_id_env", path=path
            ),
            ledger_fixture_row_count=_integer(
                raw, "ledger_fixture_row_count", path=path, minimum=1
            ),
            ledger_fixture_sha256=fixture_sha,
        )


@dataclass(frozen=True, slots=True)
class QuiescenceConfig:
    timeout_seconds: float = 15.0
    minimum_wait_seconds: float = 1.0
    poll_interval_seconds: float = 0.25
    stable_polls: int = 3
    quiet_period_seconds: float = 1.0

    @classmethod
    def parse(cls, value: Any, *, path: str) -> QuiescenceConfig:
        raw = _require_object(value, path=path)
        _reject_unknown(
            raw,
            {
                "timeout_seconds",
                "minimum_wait_seconds",
                "poll_interval_seconds",
                "stable_polls",
                "quiet_period_seconds",
            },
            path=path,
        )
        result = cls(
            timeout_seconds=_number(
                raw, "timeout_seconds", path=path, default=15.0, minimum=1.0
            ),
            minimum_wait_seconds=_number(
                raw,
                "minimum_wait_seconds",
                path=path,
                default=1.0,
                minimum=0.0,
            ),
            poll_interval_seconds=_number(
                raw,
                "poll_interval_seconds",
                path=path,
                default=0.25,
                minimum=0.05,
            ),
            stable_polls=_integer(raw, "stable_polls", path=path, default=3, minimum=2),
            quiet_period_seconds=_number(
                raw,
                "quiet_period_seconds",
                path=path,
                default=1.0,
                minimum=0.1,
            ),
        )
        if result.minimum_wait_seconds >= result.timeout_seconds:
            raise ConfigError(
                f"{path}.minimum_wait_seconds must be below timeout_seconds"
            )
        if result.quiet_period_seconds >= result.timeout_seconds:
            raise ConfigError(
                f"{path}.quiet_period_seconds must be below timeout_seconds"
            )
        return result


@dataclass(frozen=True, slots=True)
class AcceptanceConfig:
    minimum_gain: float = 0.05
    stretch_gain: float = 0.20
    maximum_p95_regression: float = 0.02
    minimum_duplicate_read_reduction: float = 0.50
    maximum_accounting_observer_p95_us: float = 1_000.0
    maximum_accounting_observer_skew_us: float = 250.0
    min_successful_pairs_per_cell: int = 30
    bootstrap_iterations: int = 5_000
    require_minimum_gain_ci: bool = True

    @classmethod
    def parse(cls, value: Any, *, path: str) -> AcceptanceConfig:
        raw = _require_object(value, path=path)
        _reject_unknown(
            raw,
            {
                "minimum_gain",
                "stretch_gain",
                "maximum_p95_regression",
                "minimum_duplicate_read_reduction",
                "maximum_accounting_observer_p95_us",
                "maximum_accounting_observer_skew_us",
                "min_successful_pairs_per_cell",
                "bootstrap_iterations",
                "require_minimum_gain_ci",
            },
            path=path,
        )
        result = cls(
            minimum_gain=_number(
                raw, "minimum_gain", path=path, default=0.05, minimum=0.0
            ),
            stretch_gain=_number(
                raw, "stretch_gain", path=path, default=0.20, minimum=0.0
            ),
            maximum_p95_regression=_number(
                raw,
                "maximum_p95_regression",
                path=path,
                default=0.02,
                minimum=0.0,
            ),
            minimum_duplicate_read_reduction=_number(
                raw,
                "minimum_duplicate_read_reduction",
                path=path,
                default=0.50,
                minimum=0.0,
            ),
            maximum_accounting_observer_p95_us=_number(
                raw,
                "maximum_accounting_observer_p95_us",
                path=path,
                default=1_000.0,
            ),
            maximum_accounting_observer_skew_us=_number(
                raw,
                "maximum_accounting_observer_skew_us",
                path=path,
                default=250.0,
            ),
            min_successful_pairs_per_cell=_integer(
                raw,
                "min_successful_pairs_per_cell",
                path=path,
                default=30,
                minimum=1,
            ),
            bootstrap_iterations=_integer(
                raw,
                "bootstrap_iterations",
                path=path,
                default=5_000,
                minimum=500,
            ),
            require_minimum_gain_ci=_bool(
                raw, "require_minimum_gain_ci", path=path, default=True
            ),
        )
        if result.minimum_gain > result.stretch_gain:
            raise ConfigError(f"{path}.stretch_gain must be >= minimum_gain")
        if result.minimum_duplicate_read_reduction > 1.0:
            raise ConfigError(f"{path}.minimum_duplicate_read_reduction must be <= 1")
        return result


@dataclass(frozen=True, slots=True)
class CalculatedCostPricing:
    schema_version: str
    provider: str
    model: str
    source_url: str
    usage_source_url: str
    verified_on: str
    rate_unit: str
    input_uncached: Decimal
    cached_input: Decimal
    output: Decimal
    reasoning_token_treatment: str

    @classmethod
    def parse(cls, value: Any, *, path: str) -> CalculatedCostPricing:
        raw = _require_object(value, path=path)
        _reject_unknown(
            raw,
            {
                "schema_version",
                "provider",
                "model",
                "source_url",
                "usage_source_url",
                "verified_on",
                "rate_unit",
                "rates_per_million_tokens",
                "reasoning_token_treatment",
            },
            path=path,
        )
        if raw.get("schema_version") != "vestry-calculated-cost.v1":
            raise ConfigError(
                f"{path}.schema_version must be vestry-calculated-cost.v1"
            )
        if raw.get("rate_unit") != "USD_per_million_provider_metered_tokens":
            raise ConfigError(f"{path}.rate_unit is invalid")
        if raw.get("reasoning_token_treatment") != "included_in_output_tokens":
            raise ConfigError(
                f"{path}.reasoning_token_treatment must be included_in_output_tokens"
            )
        verified_on = _required_text(raw, "verified_on", path=path)
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", verified_on):
            raise ConfigError(f"{path}.verified_on must be an ISO calendar date")
        source_url = _required_text(raw, "source_url", path=path)
        if not source_url.startswith("https://"):
            raise ConfigError(f"{path}.source_url must be HTTPS")
        usage_source_url = _required_text(raw, "usage_source_url", path=path)
        if not usage_source_url.startswith("https://"):
            raise ConfigError(f"{path}.usage_source_url must be HTTPS")
        rates = _require_object(
            raw.get("rates_per_million_tokens"),
            path=f"{path}.rates_per_million_tokens",
        )
        _reject_unknown(
            rates,
            {"input_uncached", "cached_input", "output"},
            path=f"{path}.rates_per_million_tokens",
        )

        def rate(name: str) -> Decimal:
            value = rates.get(name)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(
                    f"{path}.rates_per_million_tokens.{name} must be a decimal string"
                )
            try:
                parsed = Decimal(value)
            except InvalidOperation as exc:
                raise ConfigError(
                    f"{path}.rates_per_million_tokens.{name} is invalid"
                ) from exc
            if not parsed.is_finite() or parsed < 0:
                raise ConfigError(
                    f"{path}.rates_per_million_tokens.{name} must be nonnegative"
                )
            return parsed

        return cls(
            schema_version="vestry-calculated-cost.v1",
            provider=_required_text(raw, "provider", path=path),
            model=_required_text(raw, "model", path=path),
            source_url=source_url,
            usage_source_url=usage_source_url,
            verified_on=verified_on,
            rate_unit="USD_per_million_provider_metered_tokens",
            input_uncached=rate("input_uncached"),
            cached_input=rate("cached_input"),
            output=rate("output"),
            reasoning_token_treatment="included_in_output_tokens",
        )

    def calculate_nano_usd(
        self,
        *,
        input_tokens: int,
        cached_input_tokens: int,
        output_tokens: int,
    ) -> int:
        if min(input_tokens, cached_input_tokens, output_tokens) < 0:
            raise ValueError("provider-metered token counts must be nonnegative")
        if cached_input_tokens > input_tokens:
            raise ValueError("cached input tokens cannot exceed input tokens")
        # USD / 1M tokens converted to nano-USD is exactly rate * 1000/token.
        nano_usd = Decimal(1000) * (
            Decimal(input_tokens - cached_input_tokens) * self.input_uncached
            + Decimal(cached_input_tokens) * self.cached_input
            + Decimal(output_tokens) * self.output
        )
        return int(nano_usd.to_integral_value(rounding=ROUND_HALF_UP))

    def public_dict(self) -> JsonObject:
        return {
            "schema_version": self.schema_version,
            "provider": self.provider,
            "model": self.model,
            "source_url": self.source_url,
            "usage_source_url": self.usage_source_url,
            "verified_on": self.verified_on,
            "rate_unit": self.rate_unit,
            "rates_per_million_tokens": {
                "input_uncached": str(self.input_uncached),
                "cached_input": str(self.cached_input),
                "output": str(self.output),
            },
            "reasoning_token_treatment": self.reasoning_token_treatment,
            "cost_label": "calculated_cost",
        }


@dataclass(frozen=True, slots=True)
class SuiteManifest:
    suite_id: str
    suite_profile: Literal["performance", "execution_audit"]
    accounting_observer_contract_sha256: str
    execution_audit_contract_sha256: str | None
    arms: tuple[ArmConfig, ArmConfig]
    provider: str
    model: str
    model_profile_id: str
    reasoning_mode: str
    allowed_provider_models: tuple[str, ...]
    required_scenario_provider_models: tuple[str, ...]
    calculated_cost_pricing: CalculatedCostPricing
    concurrency: int
    repetitions: int
    warmups: int
    request_timeout_seconds: float
    health_timeout_seconds: float
    terminal_grace_ms: int
    history_poll_timeout_seconds: float
    quiescence: QuiescenceConfig
    acceptance: AcceptanceConfig
    controls: JsonObject
    environment: JsonObject

    @classmethod
    def load(cls, path: Path) -> SuiteManifest:
        raw_bytes = path.read_bytes()
        try:
            raw = _require_object(json.loads(raw_bytes), path="manifest")
        except json.JSONDecodeError as exc:
            raise ConfigError(f"manifest is not valid JSON: {exc}") from exc
        _reject_unknown(
            raw,
            {
                "schema_version",
                "suite_id",
                "suite_profile",
                "accounting_observer_contract_sha256",
                "execution_audit_contract_sha256",
                "arms",
                "provider",
                "model",
                "model_profile_id",
                "reasoning_mode",
                "allowed_provider_models",
                "required_scenario_provider_models",
                "calculated_cost_pricing",
                "concurrency",
                "repetitions",
                "warmups",
                "request_timeout_seconds",
                "health_timeout_seconds",
                "terminal_grace_ms",
                "history_poll_timeout_seconds",
                "quiescence",
                "acceptance",
                "controls",
                "environment",
            },
            path="manifest",
        )
        if raw.get("schema_version") != SCHEMA_VERSION:
            raise ConfigError(
                f"manifest.schema_version must be exactly {SCHEMA_VERSION!r}"
            )
        suite_profile = _required_text(raw, "suite_profile", path="manifest")
        if suite_profile not in {"performance", "execution_audit"}:
            raise ConfigError(
                "manifest.suite_profile must be performance or execution_audit"
            )
        accounting_contract_sha = _required_text(
            raw, "accounting_observer_contract_sha256", path="manifest"
        )
        if not re.fullmatch(r"[0-9a-f]{64}", accounting_contract_sha):
            raise ConfigError(
                "manifest.accounting_observer_contract_sha256 must be lowercase SHA-256"
            )
        audit_contract_sha = _optional_text(
            raw, "execution_audit_contract_sha256", path="manifest"
        )
        raw_arms = raw.get("arms")
        if not isinstance(raw_arms, list) or len(raw_arms) != 2:
            raise ConfigError("manifest.arms must contain exactly old and new")
        parsed = tuple(
            ArmConfig.parse(item, path=f"manifest.arms[{index}]")
            for index, item in enumerate(raw_arms)
        )
        by_id = {arm.arm_id: arm for arm in parsed}
        if set(by_id) != {"old", "new"}:
            raise ConfigError("manifest.arms must contain one old and one new arm")
        if by_id["old"].base_url == by_id["new"].base_url:
            raise ConfigError("old and new base_url values must be different")
        controls = _require_object(raw.get("controls"), path="manifest.controls")
        environment = _require_object(
            raw.get("environment"), path="manifest.environment"
        )
        if not controls or not environment:
            raise ConfigError("manifest.controls and environment must be frozen")
        required_background_controls = {
            "accounting_observer_enabled": True,
            "memory_extractor_enabled": False,
            "attribution_evaluator_enabled": False,
            "session_title_enabled": True,
            "post_turn_accounting_barrier": "run_scoped_sealed_jobs",
        }
        mismatched_background_controls = [
            key
            for key, expected in required_background_controls.items()
            if controls.get(key) != expected
        ]
        if mismatched_background_controls:
            raise ConfigError(
                "manifest.controls must disable unobservable post-turn AI jobs and "
                "enable the run-scoped accounting seal: "
                + ", ".join(mismatched_background_controls)
            )
        expected_tool_audit = suite_profile == "execution_audit"
        if controls.get("execution_tool_audit_enabled") is not expected_tool_audit:
            raise ConfigError(
                "manifest.controls.execution_tool_audit_enabled does not match "
                "suite_profile"
            )
        required_environment = {
            "dependency_lock_sha256",
            "old_database_snapshot_sha256",
            "new_database_snapshot_sha256",
            "timezone",
            "business_date",
            "host_class",
        }
        missing_environment = sorted(required_environment - set(environment))
        if missing_environment:
            raise ConfigError(
                "manifest.environment is missing frozen fields: "
                + ", ".join(missing_environment)
            )
        for key in required_environment:
            value = environment.get(key)
            if (
                not isinstance(value, str)
                or not value.strip()
                or "REPLACE_WITH" in value.upper()
            ):
                raise ConfigError(
                    f"manifest.environment.{key} must be a captured value"
                )
        for key in (
            "dependency_lock_sha256",
            "old_database_snapshot_sha256",
            "new_database_snapshot_sha256",
        ):
            if not re.fullmatch(r"[0-9a-f]{64}", str(environment[key])):
                raise ConfigError(
                    f"manifest.environment.{key} must be lowercase SHA-256"
                )
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(environment["business_date"])):
            raise ConfigError(
                "manifest.environment.business_date must be an ISO calendar date"
            )
        old_fixture = by_id["old"].ledger_fixture_sha256
        new_fixture = by_id["new"].ledger_fixture_sha256
        if (
            by_id["old"].ledger_fixture_row_count
            != by_id["new"].ledger_fixture_row_count
            or old_fixture != new_fixture
        ):
            raise ConfigError("old and new ledger fixture attestations must match")
        if suite_profile == "execution_audit":
            if not audit_contract_sha or not re.fullmatch(
                r"[0-9a-f]{64}", audit_contract_sha
            ):
                raise ConfigError(
                    "execution_audit profile requires a lowercase contract SHA-256"
                )
            if any(
                not arm.execution_audit_observer_sha
                for arm in (by_id["old"], by_id["new"])
            ):
                raise ConfigError(
                    "execution_audit profile requires each arm's observer revision"
                )
        elif audit_contract_sha is not None or any(
            arm.execution_audit_observer_sha for arm in (by_id["old"], by_id["new"])
        ):
            raise ConfigError(
                "performance profile must run clean builds without audit overlays"
            )
        if (
            environment["old_database_snapshot_sha256"] != old_fixture
            or environment["new_database_snapshot_sha256"] != new_fixture
        ):
            raise ConfigError(
                "database snapshot hashes must equal the canonical ledger fixture hash"
            )
        allowed = _string_tuple(raw, "allowed_provider_models", path="manifest")
        primary_provider = _required_text(raw, "provider", path="manifest")
        primary_model = _required_text(raw, "model", path="manifest")
        if primary_provider != "glm":
            raise ConfigError("manifest.provider must be glm for GLM-only acceptance")
        if primary_model != "glm-5.1":
            raise ConfigError("manifest.model must be the frozen GLM-5.1 release model")
        if _required_text(raw, "model_profile_id", path="manifest") != (
            "glm-5.1-thinking"
        ):
            raise ConfigError(
                "manifest.model_profile_id must be glm-5.1-thinking"
            )
        if _required_text(raw, "reasoning_mode", path="manifest") != "none":
            raise ConfigError(
                "manifest.reasoning_mode must be none because GLM-5.1 has no "
                "effort field"
            )
        if allowed != (f"glm:{primary_model}",):
            raise ConfigError(
                "manifest.allowed_provider_models must contain only the frozen "
                "GLM model"
            )
        if f"{primary_provider}:{primary_model}" not in allowed:
            raise ConfigError(
                "manifest.allowed_provider_models must include provider:model"
            )
        required_scenarios = _string_tuple(
            raw, "required_scenario_provider_models", path="manifest"
        )
        if f"chat|{primary_provider}:{primary_model}" not in required_scenarios:
            raise ConfigError(
                "manifest.required_scenario_provider_models must include "
                "the primary chat provider:model"
            )
        for value in required_scenarios:
            scenario, separator, provider_model = value.partition("|")
            if not separator or not scenario or provider_model not in allowed:
                raise ConfigError(
                    "manifest.required_scenario_provider_models entries must be "
                    "scenario|allowed-provider:model"
                )
        expected_scenarios = {
            f"chat|{primary_provider}:{primary_model}",
            f"turn_prefetch|{primary_provider}:{primary_model}",
            f"session_title|{primary_provider}:{primary_model}",
        }
        if set(required_scenarios) != expected_scenarios:
            raise ConfigError(
                "manifest.required_scenario_provider_models must freeze all GLM slots"
            )
        calculated_cost_pricing = CalculatedCostPricing.parse(
            raw.get("calculated_cost_pricing"),
            path="manifest.calculated_cost_pricing",
        )
        if (
            calculated_cost_pricing.provider != primary_provider
            or calculated_cost_pricing.model != primary_model
        ):
            raise ConfigError(
                "manifest.calculated_cost_pricing must match the frozen GLM model"
            )
        expected_rates = (Decimal("1.4"), Decimal("0.26"), Decimal("4.4"))
        observed_rates = (
            calculated_cost_pricing.input_uncached,
            calculated_cost_pricing.cached_input,
            calculated_cost_pricing.output,
        )
        if (
            calculated_cost_pricing.source_url
            != "https://docs.z.ai/guides/overview/pricing"
            or calculated_cost_pricing.usage_source_url
            != "https://docs.z.ai/api-reference/llm/chat-completion"
            or observed_rates != expected_rates
        ):
            raise ConfigError(
                "manifest.calculated_cost_pricing must match the frozen official "
                "GLM-5.1 rate card"
            )
        return cls(
            suite_id=_required_text(raw, "suite_id", path="manifest"),
            suite_profile=suite_profile,  # type: ignore[arg-type]
            accounting_observer_contract_sha256=accounting_contract_sha,
            execution_audit_contract_sha256=audit_contract_sha,
            arms=(by_id["old"], by_id["new"]),
            provider=_required_text(raw, "provider", path="manifest"),
            model=_required_text(raw, "model", path="manifest"),
            model_profile_id=_required_text(raw, "model_profile_id", path="manifest"),
            reasoning_mode=_required_text(raw, "reasoning_mode", path="manifest"),
            allowed_provider_models=allowed,
            required_scenario_provider_models=required_scenarios,
            calculated_cost_pricing=calculated_cost_pricing,
            concurrency=_integer(raw, "concurrency", path="manifest", minimum=1),
            repetitions=_integer(raw, "repetitions", path="manifest", minimum=1),
            warmups=_integer(raw, "warmups", path="manifest", default=0, minimum=0),
            request_timeout_seconds=_number(
                raw,
                "request_timeout_seconds",
                path="manifest",
                default=180.0,
                minimum=1.0,
            ),
            health_timeout_seconds=_number(
                raw,
                "health_timeout_seconds",
                path="manifest",
                default=10.0,
                minimum=1.0,
            ),
            terminal_grace_ms=_integer(
                raw,
                "terminal_grace_ms",
                path="manifest",
                default=100,
                minimum=0,
            ),
            history_poll_timeout_seconds=_number(
                raw,
                "history_poll_timeout_seconds",
                path="manifest",
                default=20.0,
                minimum=1.0,
            ),
            quiescence=QuiescenceConfig.parse(
                raw.get("quiescence", {}), path="manifest.quiescence"
            ),
            acceptance=AcceptanceConfig.parse(
                raw.get("acceptance", {}), path="manifest.acceptance"
            ),
            controls=controls,
            environment=environment,
        )

    def arm(self, arm_id: Literal["old", "new"]) -> ArmConfig:
        return next(arm for arm in self.arms if arm.arm_id == arm_id)


@dataclass(frozen=True, slots=True)
class ExpectedStep:
    terminal: Literal["completed", "failed", "either"] = "completed"
    min_tool_calls: int = 0
    max_tool_calls: int | None = None
    min_permission_requests: int = 0
    min_retrieval_events: int = 0
    max_retrieval_events: int | None = None
    required_tools: tuple[str, ...] = ()
    forbidden_tools: tuple[str, ...] = ()
    required_successful_tools: tuple[str, ...] = ()
    max_tool_result_errors: int | None = None
    require_tool_result_for_every_call: bool = False
    answer_must_contain: tuple[str, ...] = ()
    answer_must_match_regex: tuple[str, ...] = ()
    answer_must_not_contain: tuple[str, ...] = ()
    answer_must_not_match_regex: tuple[str, ...] = ()
    min_attributed_claims: int = 0
    min_verified_claims: int = 0
    min_attribution_sources: int = 0
    max_attribution_errors: int | None = None
    min_proposal_refs: int = 0
    require_verification_passed: bool = False
    old: ExpectedStep | None = None
    new: ExpectedStep | None = None

    @staticmethod
    def _contract_fields() -> set[str]:
        return {
            "terminal",
            "min_tool_calls",
            "max_tool_calls",
            "min_permission_requests",
            "min_retrieval_events",
            "max_retrieval_events",
            "required_tools",
            "forbidden_tools",
            "required_successful_tools",
            "max_tool_result_errors",
            "require_tool_result_for_every_call",
            "answer_must_contain",
            "answer_must_match_regex",
            "answer_must_not_contain",
            "answer_must_not_match_regex",
            "min_attributed_claims",
            "min_verified_claims",
            "min_attribution_sources",
            "max_attribution_errors",
            "min_proposal_refs",
            "require_verification_passed",
        }

    @classmethod
    def parse(
        cls,
        value: Any,
        *,
        path: str,
        _allow_arm_overrides: bool = True,
    ) -> ExpectedStep:
        raw = _require_object(value, path=path)
        contract_fields = cls._contract_fields()
        allowed = contract_fields | ({"old", "new"} if _allow_arm_overrides else set())
        _reject_unknown(raw, allowed, path=path)
        arm_values = {key: raw.pop(key, None) for key in ("old", "new")}
        terminal = raw.get("terminal", "completed")
        if terminal not in {"completed", "failed", "either"}:
            raise ConfigError(f"{path}.terminal is invalid")
        maximum = raw.get("max_tool_calls")
        if maximum is not None and (
            isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 0
        ):
            raise ConfigError(f"{path}.max_tool_calls must be null or >= 0")
        minimum = _integer(raw, "min_tool_calls", path=path, default=0, minimum=0)
        if maximum is not None and maximum < minimum:
            raise ConfigError(f"{path}.max_tool_calls is below min_tool_calls")
        maximum_retrieval = raw.get("max_retrieval_events")
        if maximum_retrieval is not None and (
            isinstance(maximum_retrieval, bool)
            or not isinstance(maximum_retrieval, int)
            or maximum_retrieval < 0
        ):
            raise ConfigError(f"{path}.max_retrieval_events must be null or >= 0")
        minimum_retrieval = _integer(
            raw, "min_retrieval_events", path=path, default=0, minimum=0
        )
        if maximum_retrieval is not None and maximum_retrieval < minimum_retrieval:
            raise ConfigError(
                f"{path}.max_retrieval_events is below min_retrieval_events"
            )
        answer_patterns = _string_tuple(raw, "answer_must_match_regex", path=path)
        forbidden_answer_patterns = _string_tuple(
            raw, "answer_must_not_match_regex", path=path
        )
        for pattern in (*answer_patterns, *forbidden_answer_patterns):
            if len(pattern) > 512:
                raise ConfigError(f"{path}.answer_must_match_regex pattern is too long")
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ConfigError(
                    f"{path}.answer_must_match_regex contains invalid regex"
                ) from exc
        result = cls(
            terminal=terminal,
            min_tool_calls=minimum,
            max_tool_calls=maximum,
            min_permission_requests=_integer(
                raw,
                "min_permission_requests",
                path=path,
                default=0,
                minimum=0,
            ),
            min_retrieval_events=minimum_retrieval,
            max_retrieval_events=maximum_retrieval,
            required_tools=_string_tuple(raw, "required_tools", path=path),
            forbidden_tools=_string_tuple(raw, "forbidden_tools", path=path),
            required_successful_tools=_string_tuple(
                raw, "required_successful_tools", path=path
            ),
            max_tool_result_errors=cls._optional_nonnegative_integer(
                raw, "max_tool_result_errors", path=path
            ),
            require_tool_result_for_every_call=_bool(
                raw,
                "require_tool_result_for_every_call",
                path=path,
                default=False,
            ),
            answer_must_contain=_string_tuple(raw, "answer_must_contain", path=path),
            answer_must_match_regex=answer_patterns,
            answer_must_not_contain=_string_tuple(
                raw, "answer_must_not_contain", path=path
            ),
            answer_must_not_match_regex=forbidden_answer_patterns,
            min_attributed_claims=_integer(
                raw, "min_attributed_claims", path=path, default=0, minimum=0
            ),
            min_verified_claims=_integer(
                raw, "min_verified_claims", path=path, default=0, minimum=0
            ),
            min_attribution_sources=_integer(
                raw, "min_attribution_sources", path=path, default=0, minimum=0
            ),
            max_attribution_errors=cls._optional_nonnegative_integer(
                raw, "max_attribution_errors", path=path
            ),
            min_proposal_refs=_integer(
                raw, "min_proposal_refs", path=path, default=0, minimum=0
            ),
            require_verification_passed=_bool(
                raw, "require_verification_passed", path=path, default=False
            ),
        )
        if not _allow_arm_overrides:
            return result
        parsed_arms: dict[str, ExpectedStep | None] = {"old": None, "new": None}
        for arm_id, override in arm_values.items():
            if override is None:
                continue
            override_raw = _require_object(override, path=f"{path}.{arm_id}")
            _reject_unknown(
                override_raw,
                contract_fields,
                path=f"{path}.{arm_id}",
            )
            parsed_arms[arm_id] = cls.parse(
                {**raw, **override_raw},
                path=f"{path}.{arm_id}",
                _allow_arm_overrides=False,
            )
        return replace(result, old=parsed_arms["old"], new=parsed_arms["new"])

    @staticmethod
    def _optional_nonnegative_integer(
        raw: Mapping[str, Any], key: str, *, path: str
    ) -> int | None:
        value = raw.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ConfigError(f"{path}.{key} must be null or >= 0")
        return value

    def for_arm(self, arm_id: Literal["old", "new"]) -> ExpectedStep:
        override = self.old if arm_id == "old" else self.new
        return override or replace(self, old=None, new=None)


@dataclass(frozen=True, slots=True)
class CaseStep:
    step_id: str
    query: str
    measured: bool
    mode: Literal["new", "edit", "regenerate"]
    interaction_from_step: str | None
    expected_active_tip_from_step: str | None
    permission_decision: Literal["approve", "deny", "none"]
    repeat: int
    current_route: str | None
    active_ledger_id: str | None
    enable_web_search: bool
    expected: ExpectedStep

    @classmethod
    def parse(cls, value: Any, *, path: str) -> CaseStep:
        raw = _require_object(value, path=path)
        _reject_unknown(
            raw,
            {
                "id",
                "query",
                "measured",
                "mode",
                "interaction_from_step",
                "expected_active_tip_from_step",
                "permission_decision",
                "repeat",
                "current_route",
                "active_ledger_id",
                "enable_web_search",
                "expected",
            },
            path=path,
        )
        mode = raw.get("mode", "new")
        if mode not in {"new", "edit", "regenerate"}:
            raise ConfigError(f"{path}.mode is invalid")
        permission = raw.get("permission_decision", "none")
        if permission not in {"approve", "deny", "none"}:
            raise ConfigError(f"{path}.permission_decision is invalid")
        source = _optional_text(raw, "interaction_from_step", path=path)
        if mode in {"edit", "regenerate"} and source is None:
            raise ConfigError(f"{path}.interaction_from_step is required for {mode}")
        return cls(
            step_id=_required_text(raw, "id", path=path),
            query=_required_text(raw, "query", path=path),
            measured=_bool(raw, "measured", path=path, default=True),
            mode=mode,
            interaction_from_step=source,
            expected_active_tip_from_step=_optional_text(
                raw, "expected_active_tip_from_step", path=path
            ),
            permission_decision=permission,
            repeat=_integer(raw, "repeat", path=path, default=1, minimum=1),
            current_route=_optional_text(raw, "current_route", path=path),
            active_ledger_id=_optional_text(raw, "active_ledger_id", path=path),
            enable_web_search=_bool(raw, "enable_web_search", path=path, default=False),
            expected=ExpectedStep.parse(
                raw.get("expected", {}), path=f"{path}.expected"
            ),
        )

    def expand(self) -> tuple[CaseStep, ...]:
        if self.repeat == 1:
            return (self,)
        return tuple(
            replace(
                self,
                step_id=f"{self.step_id}_{index:03d}",
                query=self.query.replace("{iteration}", str(index)),
                repeat=1,
            )
            for index in range(1, self.repeat + 1)
        )


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    case_id: str
    weight: float
    steps: tuple[CaseStep, ...]
    forbidden_sentinels: tuple[str, ...]

    @classmethod
    def parse(cls, value: Any, *, path: str) -> BenchmarkCase:
        raw = _require_object(value, path=path)
        _reject_unknown(
            raw,
            {"id", "weight", "steps", "forbidden_sentinels"},
            path=path,
        )
        raw_steps = raw.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise ConfigError(f"{path}.steps must be a non-empty list")
        parsed_steps = tuple(
            CaseStep.parse(item, path=f"{path}.steps[{index}]")
            for index, item in enumerate(raw_steps)
        )
        expanded = tuple(
            step for original in parsed_steps for step in original.expand()
        )
        ids = [step.step_id for step in expanded]
        if len(ids) != len(set(ids)):
            raise ConfigError(f"{path}.steps expand to duplicate ids")
        sentinels = _string_tuple(raw, "forbidden_sentinels", path=path)
        if any(len(sentinel) < 8 for sentinel in sentinels):
            raise ConfigError(f"{path}.forbidden_sentinels must be at least 8 chars")
        if not any(step.measured for step in expanded):
            raise ConfigError(f"{path} must have at least one measured step")
        known_ids = set(ids)
        for step in expanded:
            for reference in (
                step.interaction_from_step,
                step.expected_active_tip_from_step,
            ):
                if reference is not None and reference not in known_ids:
                    raise ConfigError(
                        f"{path}.{step.step_id} references unknown step {reference!r}"
                    )
        return cls(
            case_id=_required_text(raw, "id", path=path),
            weight=_number(raw, "weight", path=path, minimum=0.000001),
            steps=expanded,
            forbidden_sentinels=sentinels,
        )

    @property
    def measured_step_count(self) -> int:
        return sum(step.measured for step in self.steps)


def load_cases(path: Path) -> tuple[BenchmarkCase, ...]:
    try:
        root = _require_object(json.loads(path.read_bytes()), path="cases")
    except json.JSONDecodeError as exc:
        raise ConfigError(f"cases is not valid JSON: {exc}") from exc
    _reject_unknown(root, {"schema_version", "cases"}, path="cases")
    if root.get("schema_version") != SCHEMA_VERSION:
        raise ConfigError(f"cases.schema_version must be {SCHEMA_VERSION!r}")
    values = root.get("cases")
    if not isinstance(values, list) or not values:
        raise ConfigError("cases.cases must be a non-empty list")
    cases = tuple(
        BenchmarkCase.parse(item, path=f"cases.cases[{index}]")
        for index, item in enumerate(values)
    )
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise ConfigError("case ids must be unique")
    required_cells = {"D1", "D2", "R1", "R2", "C1", "P1", "B1"}
    missing = sorted(required_cells - set(ids))
    if missing:
        raise ConfigError(
            "cases must include D1/D2/R1/R2/C1/P1/B1 cells; missing "
            + ", ".join(missing)
        )
    by_id = {case.case_id: case for case in cases}
    branch_case = by_id["B1"]
    if not branch_case.forbidden_sentinels or not any(
        step.measured
        and step.mode in {"edit", "regenerate"}
        and step.expected_active_tip_from_step is not None
        for step in branch_case.steps
    ):
        raise ConfigError(
            "B1 must have a non-empty forbidden sentinel and a measured "
            "edit/regenerate step pinned to the prior active tip"
        )
    duplicate_case = by_id["R2"]
    if not any(
        step.measured
        and max(
            step.expected.for_arm("old").min_tool_calls,
            step.expected.for_arm("new").min_tool_calls,
        )
        >= 2
        for step in duplicate_case.steps
    ):
        raise ConfigError("R2 must deterministically request at least two tool calls")
    fault_case = by_id.get("F1")
    if fault_case is not None and (
        len(fault_case.steps) < 2
        or not any(
            "failed"
            in {
                step.expected.for_arm("old").terminal,
                step.expected.for_arm("new").terminal,
            }
            for step in fault_case.steps
        )
    ):
        raise ConfigError("optional F1 must include a failed fault step and recovery")
    if not math.isclose(sum(case.weight for case in cases), 1.0, abs_tol=1e-9):
        raise ConfigError("case weights must sum to exactly 1.0")
    return cases


@dataclass(frozen=True, slots=True)
class UsageSnapshot:
    usage_available: bool = False
    journal_available: bool = False
    quiesced: bool = False
    provider_requests: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    calculated_cost_nano_usd: int = 0
    unattributed_usage_requests: int = 0
    scenario_counts: tuple[tuple[str, int], ...] = ()
    scenario_input_tokens: tuple[tuple[str, int], ...] = ()
    scenario_cached_input_tokens: tuple[tuple[str, int], ...] = ()
    scenario_output_tokens: tuple[tuple[str, int], ...] = ()
    scenario_reasoning_tokens: tuple[tuple[str, int], ...] = ()
    provider_model_counts: tuple[tuple[str, int], ...] = ()
    scenario_provider_model_counts: tuple[tuple[str, int], ...] = ()
    scenario_provider_model_effort_counts: tuple[tuple[str, int], ...] = ()
    logical_read_attempts: int = 0
    logical_write_attempts: int = 0
    deduplicated_read_attempts: int = 0
    replayed_read_attempts: int = 0
    replayed_write_attempts: int = 0
    physical_read_executions: int = 0
    physical_write_executions: int = 0
    duplicate_read_physical_executions: int = 0
    duplicate_write_physical_executions: int = 0
    uncertain_write_attempts: int = 0
    source_revision_mismatch_count: int = 0
    incomplete_execution_audits: int = 0

    @property
    def provider_usage_complete(self) -> bool:
        return (
            self.usage_available
            and self.quiesced
            and self.provider_requests > 0
            and self.unattributed_usage_requests == 0
            and self.input_tokens > 0
            and 0 <= self.cached_input_tokens <= self.input_tokens
            and self.output_tokens > 0
            and self.reasoning_tokens >= 0
            and self.calculated_cost_nano_usd > 0
        )


@dataclass(frozen=True, slots=True)
class ProviderMeteredUsage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0

    @property
    def nonempty(self) -> bool:
        return (
            self.input_tokens > 0
            and 0 <= self.cached_input_tokens <= self.input_tokens
            and self.output_tokens > 0
            and self.reasoning_tokens >= 0
        )

    def public_dict(self) -> JsonObject:
        return asdict(self)


def _provider_metered_usage(value: Any, *, path: str) -> ProviderMeteredUsage:
    if not isinstance(value, Mapping):
        raise ProtocolError(f"{path} is invalid")
    fields: dict[str, int] = {}
    for field in (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    ):
        raw = value.get(field)
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            raise ProtocolError(f"{path}.{field} is invalid")
        fields[field] = raw
    if fields["cached_input_tokens"] > fields["input_tokens"]:
        raise ProtocolError(f"{path} cached input exceeds total input")
    return ProviderMeteredUsage(**fields)


@dataclass(frozen=True, slots=True)
class ProviderAttemptEvidence:
    available: bool = False
    started: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    retried: int = 0
    in_flight: int = 0
    usage_reported_attempts: int = 0
    usage_missing_attempts: int = 0
    unknown_usage_attempts: int = 0
    provider_usage_evaluable: bool = False
    usage: ProviderMeteredUsage = ProviderMeteredUsage()
    terminal_usage_matches: bool = False

    @property
    def strict_usage_complete(self) -> bool:
        return (
            self.available
            and self.provider_usage_evaluable
            and self.started > 0
            and self.failed == 0
            and self.cancelled == 0
            and self.retried == 0
            and self.in_flight == 0
            and self.unknown_usage_attempts == 0
            and self.usage_missing_attempts == 0
            and self.started == self.completed == self.usage_reported_attempts
            and self.usage.nonempty
            and self.terminal_usage_matches
        )

    def public_dict(self) -> JsonObject:
        return {
            "available": self.available,
            "started": self.started,
            "completed": self.completed,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "retried": self.retried,
            "in_flight": self.in_flight,
            "usage_reported_attempts": self.usage_reported_attempts,
            "usage_missing_attempts": self.usage_missing_attempts,
            "unknown_usage_attempts": self.unknown_usage_attempts,
            "provider_usage_evaluable": self.provider_usage_evaluable,
            "usage": self.usage.public_dict(),
            "terminal_usage_matches": self.terminal_usage_matches,
            "strict_usage_complete": self.strict_usage_complete,
        }


@dataclass(frozen=True, slots=True)
class AccountingBarrierEvidence:
    available: bool = False
    contract_version: str | None = None
    contract_fingerprint: str | None = None
    terminal_event: str | None = None
    expected_jobs: int = 0
    registered_jobs: int = 0
    terminal_jobs: int = 0
    failed_jobs: int = 0
    cancelled_jobs: int = 0
    manifest_fingerprint: str | None = None
    job_kind_expected_counts: tuple[tuple[str, int], ...] = ()
    job_kind_terminal_counts: tuple[tuple[str, int], ...] = ()

    @property
    def quiescent(self) -> bool:
        return (
            self.available
            and self.expected_jobs
            == self.registered_jobs
            == self.terminal_jobs
            and self.failed_jobs == 0
            and self.cancelled_jobs == 0
        )

    def public_dict(self) -> JsonObject:
        return {
            "available": self.available,
            "contract_version": self.contract_version,
            "contract_fingerprint": self.contract_fingerprint,
            "terminal_event": self.terminal_event,
            "expected_jobs": self.expected_jobs,
            "registered_jobs": self.registered_jobs,
            "terminal_jobs": self.terminal_jobs,
            "failed_jobs": self.failed_jobs,
            "cancelled_jobs": self.cancelled_jobs,
            "manifest_fingerprint": self.manifest_fingerprint,
            "job_kind_expected_counts": dict(self.job_kind_expected_counts),
            "job_kind_terminal_counts": dict(self.job_kind_terminal_counts),
            "quiescent": self.quiescent,
        }


def _provider_attempt_evidence(
    value: Any,
    *,
    terminal_usage: Any = None,
) -> ProviderAttemptEvidence:
    if value is None:
        return ProviderAttemptEvidence()
    if not isinstance(value, Mapping):
        raise ProtocolError("terminal provider-attempt summary is invalid")
    counters: dict[str, int] = {}
    counter_fields = (
        "started",
        "completed",
        "failed",
        "cancelled",
        "retried",
        "in_flight",
        "usage_reported_attempts",
        "usage_missing_attempts",
        "unknown_usage_attempts",
    )
    for field in counter_fields:
        raw = value.get(field)
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            raise ProtocolError(f"terminal provider-attempt {field} is invalid")
        counters[field] = raw
    evaluable = value.get("provider_usage_evaluable")
    if not isinstance(evaluable, bool):
        raise ProtocolError(
            "terminal provider-attempt provider_usage_evaluable is invalid"
        )
    terminal = counters["completed"] + counters["failed"] + counters["cancelled"]
    if terminal + counters["in_flight"] != counters["started"]:
        raise ProtocolError("terminal provider-attempt counts do not reconcile")
    if counters["retried"] > counters["failed"] + counters["cancelled"]:
        raise ProtocolError("terminal provider-attempt retry count is invalid")
    if (
        counters["usage_reported_attempts"] + counters["usage_missing_attempts"]
        != counters["completed"]
    ):
        raise ProtocolError("terminal provider-attempt usage count does not reconcile")
    if counters["unknown_usage_attempts"] != (
        counters["failed"] + counters["cancelled"]
    ):
        raise ProtocolError("terminal provider-attempt unknown usage is invalid")
    expected_evaluable = bool(
        counters["started"]
        and counters["in_flight"] == 0
        and counters["completed"] == counters["started"]
        and counters["usage_reported_attempts"] == counters["started"]
        and counters["unknown_usage_attempts"] == 0
        and counters["usage_missing_attempts"] == 0
        and counters["failed"] == 0
        and counters["cancelled"] == 0
        and counters["retried"] == 0
    )
    if evaluable is not expected_evaluable:
        raise ProtocolError("terminal provider-attempt evaluability is inconsistent")
    usage = _provider_metered_usage(
        value.get("usage"),
        path="terminal provider-attempt usage",
    )
    terminal = (
        _provider_metered_usage(terminal_usage, path="terminal run usage")
        if terminal_usage is not None
        else None
    )
    return ProviderAttemptEvidence(
        available=True,
        provider_usage_evaluable=evaluable,
        usage=usage,
        terminal_usage_matches=terminal == usage,
        **counters,
    )


class UsageStore(Protocol):
    async def begin_action(self, *, user_id: str) -> int: ...

    async def collect_action(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        usage_request_count_before: int,
        quiescence: QuiescenceConfig,
    ) -> UsageSnapshot: ...

    async def close(self) -> None: ...


class PostgresAccountingStore:
    """Owner-scoped accounting across Vestry's two physical databases.

    ``ai_usage_events`` lives in the ledger database. Durable intent/tool
    journals live in the RAG database. Keeping independent pools is a hard
    correctness requirement: a single DSN can silently make half the acceptance
    evidence disappear.
    """

    def __init__(self, *, usage_pool: Any | None, journal_pool: Any | None) -> None:
        self._usage_pool = usage_pool
        self._journal_pool = journal_pool

    @staticmethod
    async def _create_pool(dsn: str, *, label: str) -> Any:
        try:
            import asyncpg
        except ImportError as exc:  # pragma: no cover - deployment dependency
            raise PreflightError("asyncpg is required for usage accounting") from exc
        try:
            # Both direct Postgres and transaction-mode poolers are supported.
            # Disabling asyncpg's prepared-statement cache avoids PgBouncer /
            # Supabase duplicate prepared-statement failures without changing
            # the benchmarked server path.
            return await asyncpg.create_pool(
                dsn=dsn,
                min_size=1,
                max_size=4,
                statement_cache_size=0,
            )
        except Exception as exc:
            raise PreflightError(f"{label} accounting database is unavailable") from exc

    @classmethod
    async def connect(
        cls,
        *,
        usage_dsn: str | None,
        journal_dsn: str | None,
    ) -> PostgresAccountingStore:
        usage_pool = journal_pool = None
        try:
            if usage_dsn:
                usage_pool = await cls._create_pool(usage_dsn, label="usage")
            if journal_dsn:
                journal_pool = await cls._create_pool(journal_dsn, label="journal")
        except BaseException:
            await asyncio.gather(
                *(
                    pool.close()
                    for pool in (usage_pool, journal_pool)
                    if pool is not None
                ),
                return_exceptions=True,
            )
            raise
        return cls(usage_pool=usage_pool, journal_pool=journal_pool)

    async def close(self) -> None:
        await asyncio.gather(
            *(
                pool.close()
                for pool in (self._usage_pool, self._journal_pool)
                if pool is not None
            ),
            return_exceptions=True,
        )

    async def preflight(
        self,
        *,
        user_id: str,
        ledger_fixture_row_count: int,
        ledger_fixture_sha256: str,
        require_execution_audit: bool,
    ) -> None:
        """Validate schemas and the owner-scoped fixture before provider traffic."""

        checks = [(self._usage_pool, "ai_usage_events")]
        if require_execution_audit or self._journal_pool is not None:
            checks.append((self._journal_pool, "rag_intent_tool_execution_attempts"))
        for pool, relation in checks:
            if pool is None:
                raise PreflightError(
                    f"accounting database for {relation} is not configured"
                )
            try:
                async with pool.acquire() as conn, conn.transaction():
                    await conn.execute(
                        "SELECT set_config('app.current_user_id', $1, true)", user_id
                    )
                    resolved = await conn.fetchval(
                        "SELECT to_regclass($1)::text", relation
                    )
            except Exception as exc:
                raise PreflightError(
                    f"accounting relation {relation} is unavailable"
                ) from exc
            if not isinstance(resolved, str) or resolved.rsplit(".", 1)[-1] != relation:
                raise PreflightError(f"accounting relation {relation} is unavailable")

        assert self._usage_pool is not None
        try:
            async with self._usage_pool.acquire() as conn, conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_user_id', $1, true)", user_id
                )
                rows = await conn.fetch(
                    """
                    SELECT t.external_ref, t.type, t.amount::text AS amount,
                           t.currency, t.date::text AS date, t.description,
                           t.tags::text AS tags, a.name AS account_name,
                           ca.name AS counter_account_name,
                           c.name AS category_name, l.reporting_currency
                    FROM current_transactions t
                    JOIN ledgers l ON l.id = t.ledger_id
                    JOIN accounts a ON a.id = t.account_id
                    LEFT JOIN accounts ca ON ca.id = t.counter_account_id
                    LEFT JOIN categories c ON c.id = t.category_id
                    WHERE l.owner_user_id = $1
                    ORDER BY t.external_ref NULLS LAST, t.id::text
                    """,
                    user_id,
                )
        except Exception as exc:
            raise PreflightError("canonical ledger fixture is unavailable") from exc
        projection = [dict(row) for row in rows]
        observed_hash = _sha256_text(_canonical_json(projection))
        if len(projection) != ledger_fixture_row_count:
            raise PreflightError("canonical ledger fixture row count does not match")
        if observed_hash != ledger_fixture_sha256:
            raise PreflightError("canonical ledger fixture hash does not match")

    async def _usage_metrics(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> dict[str, Any]:
        if self._usage_pool is None:
            return {}
        async with self._usage_pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "SELECT set_config('app.current_user_id', $1, true)", user_id
            )
            rows = await conn.fetch(
                """
                SELECT scenario, provider, model, reasoning_effort,
                       COUNT(*)::bigint AS requests,
                       COALESCE(SUM(input_tokens), 0)::bigint AS input_tokens,
                       COALESCE(SUM(cached_input_tokens), 0)::bigint AS cached_tokens,
                       COALESCE(SUM(output_tokens), 0)::bigint AS output_tokens,
                       COALESCE(SUM(reasoning_tokens), 0)::bigint AS reasoning_tokens
                FROM ai_usage_events
                WHERE user_id = $1
                  AND session_id = $2
                  AND run_id = $3
                GROUP BY scenario, provider, model, reasoning_effort
                ORDER BY scenario, provider, model, reasoning_effort
                """,
                user_id,
                session_id,
                run_id,
            )

        scenario_counts: Counter[str] = Counter()
        scenario_input_tokens: Counter[str] = Counter()
        scenario_cached_input_tokens: Counter[str] = Counter()
        scenario_output_tokens: Counter[str] = Counter()
        scenario_reasoning_tokens: Counter[str] = Counter()
        provider_models: Counter[str] = Counter()
        scenario_provider_models: Counter[str] = Counter()
        scenario_provider_model_efforts: Counter[str] = Counter()
        totals: Counter[str] = Counter()
        for row in rows:
            requests = int(row["requests"] or 0)
            scenario = str(row["scenario"])
            provider_model = f"{row['provider']}:{row['model']}"
            scenario_counts[scenario] += requests
            provider_models[provider_model] += requests
            scenario_provider_models[f"{scenario}|{provider_model}"] += requests
            effort = str(row["reasoning_effort"] or "none")
            scenario_provider_model_efforts[
                f"{scenario}|{provider_model}|{effort}"
            ] += requests
            for source, target in (
                ("requests", "provider_requests"),
                ("input_tokens", "input_tokens"),
                ("cached_tokens", "cached_input_tokens"),
                ("output_tokens", "output_tokens"),
                ("reasoning_tokens", "reasoning_tokens"),
            ):
                totals[target] += int(row[source] or 0)
            scenario_input_tokens[scenario] += int(row["input_tokens"] or 0)
            scenario_cached_input_tokens[scenario] += int(row["cached_tokens"] or 0)
            scenario_output_tokens[scenario] += int(row["output_tokens"] or 0)
            scenario_reasoning_tokens[scenario] += int(
                row["reasoning_tokens"] or 0
            )
        return {
            **totals,
            "scenario_counts": tuple(sorted(scenario_counts.items())),
            "scenario_input_tokens": tuple(sorted(scenario_input_tokens.items())),
            "scenario_cached_input_tokens": tuple(
                sorted(scenario_cached_input_tokens.items())
            ),
            "scenario_output_tokens": tuple(
                sorted(scenario_output_tokens.items())
            ),
            "scenario_reasoning_tokens": tuple(
                sorted(scenario_reasoning_tokens.items())
            ),
            "provider_model_counts": tuple(sorted(provider_models.items())),
            "scenario_provider_model_counts": tuple(
                sorted(scenario_provider_models.items())
            ),
            "scenario_provider_model_effort_counts": tuple(
                sorted(scenario_provider_model_efforts.items())
            ),
        }

    async def begin_action(self, *, user_id: str) -> int:
        if self._usage_pool is None:
            return 0
        async with self._usage_pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "SELECT set_config('app.current_user_id', $1, true)", user_id
            )
            value = await conn.fetchval(
                "SELECT COUNT(*)::bigint FROM ai_usage_events WHERE user_id = $1",
                user_id,
            )
        return int(value or 0)

    async def _journal_metrics(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> dict[str, int]:
        if self._journal_pool is None:
            return {}
        async with self._journal_pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "SELECT set_config('app.current_user_id', $1, true)", user_id
            )
            rows = await conn.fetch(
                """
                SELECT attempt_id::text AS attempt_id, provider_turn, tool_name,
                       arguments_hash, semantic_key, read_only, stage,
                       source_revision
                FROM rag_intent_tool_execution_attempts
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                ORDER BY created_at, event_id
                """,
                user_id,
                session_id,
                run_id,
            )

        attempts: dict[str, dict[str, Any]] = {}
        for row in rows:
            attempt_id = str(row["attempt_id"])
            item = attempts.setdefault(
                attempt_id,
                {
                    "provider_turn": int(row["provider_turn"]),
                    "tool_name": str(row["tool_name"]),
                    "arguments_hash": str(row["arguments_hash"]),
                    "semantic_key": str(row["semantic_key"]),
                    "read_only": bool(row["read_only"]),
                    "stages": set(),
                    "source_revisions": set(),
                },
            )
            item["stages"].add(str(row["stage"]))
            if row["source_revision"] is not None:
                item["source_revisions"].add(str(row["source_revision"]))

        read_physical: Counter[tuple[str, str]] = Counter()
        write_physical: Counter[tuple[int, str]] = Counter()
        logical_reads = logical_writes = 0
        deduplicated_reads = replayed_reads = replayed_writes = 0
        physical_reads = physical_writes = 0
        uncertain_writes = source_revision_mismatches = incomplete = 0
        resolution_stages = {
            "deduplicated",
            "replay",
            "uncertain",
            "physical_completed",
            "physical_cancelled",
            "physical_failed",
        }
        physical_terminal_stages = {
            "physical_completed",
            "physical_cancelled",
            "physical_failed",
        }
        for item in attempts.values():
            stages = item["stages"]
            read_only = bool(item["read_only"])
            if "logical_admitted" in stages:
                if read_only:
                    logical_reads += 1
                else:
                    logical_writes += 1
            if read_only and "deduplicated" in stages:
                deduplicated_reads += 1
            if read_only and "replay" in stages:
                replayed_reads += 1
            if not read_only and "replay" in stages:
                replayed_writes += 1
            source_revisions = item["source_revisions"]
            if len(source_revisions) > 1:
                source_revision_mismatches += 1
            if "physical_started" in stages:
                semantic_key = str(item["semantic_key"])
                if read_only:
                    physical_reads += 1
                    read_physical[
                        (
                            semantic_key,
                            next(iter(source_revisions), "unknown"),
                        )
                    ] += 1
                else:
                    physical_writes += 1
                    write_physical[(int(item["provider_turn"]), semantic_key)] += 1
            if not read_only and "uncertain" in stages:
                uncertain_writes += 1
            physical_terminals = stages & physical_terminal_stages
            invalid_physical_lifecycle = (
                (bool(physical_terminals) != ("physical_started" in stages))
                or len(physical_terminals) > 1
                or ("physical_started" in stages and "journal_claimed" not in stages)
                or (
                    bool(stages & {"replay", "uncertain", "deduplicated"})
                    and bool(stages & ({"physical_started"} | physical_terminal_stages))
                )
                or (
                    "journal_claimed" in stages
                    and not (stages & {"replay", "uncertain"})
                    and (
                        "physical_started" not in stages or len(physical_terminals) != 1
                    )
                )
            )
            if (
                "logical_admitted" not in stages
                or len(stages & resolution_stages) != 1
                or invalid_physical_lifecycle
            ):
                incomplete += 1
        return {
            "logical_read_attempts": logical_reads,
            "logical_write_attempts": logical_writes,
            "deduplicated_read_attempts": deduplicated_reads,
            "replayed_read_attempts": replayed_reads,
            "replayed_write_attempts": replayed_writes,
            "physical_read_executions": physical_reads,
            "physical_write_executions": physical_writes,
            "duplicate_read_physical_executions": sum(
                max(0, count - 1) for count in read_physical.values()
            ),
            "duplicate_write_physical_executions": sum(
                max(0, count - 1) for count in write_physical.values()
            ),
            "uncertain_write_attempts": uncertain_writes,
            "source_revision_mismatch_count": source_revision_mismatches,
            "incomplete_execution_audits": incomplete,
        }

    async def _snapshot(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        usage_request_count_before: int,
    ) -> UsageSnapshot:
        usage, journal, usage_request_count_after = await asyncio.gather(
            self._usage_metrics(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
            ),
            self._journal_metrics(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
            ),
            self.begin_action(user_id=user_id),
        )
        provider_requests = int(usage.get("provider_requests", 0))
        return UsageSnapshot(
            usage_available=self._usage_pool is not None,
            journal_available=self._journal_pool is not None,
            provider_requests=provider_requests,
            input_tokens=int(usage.get("input_tokens", 0)),
            cached_input_tokens=int(usage.get("cached_input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            reasoning_tokens=int(usage.get("reasoning_tokens", 0)),
            unattributed_usage_requests=max(
                0,
                usage_request_count_after
                - usage_request_count_before
                - provider_requests,
            ),
            scenario_counts=tuple(usage.get("scenario_counts", ())),
            scenario_input_tokens=tuple(usage.get("scenario_input_tokens", ())),
            scenario_cached_input_tokens=tuple(
                usage.get("scenario_cached_input_tokens", ())
            ),
            scenario_output_tokens=tuple(usage.get("scenario_output_tokens", ())),
            scenario_reasoning_tokens=tuple(
                usage.get("scenario_reasoning_tokens", ())
            ),
            provider_model_counts=tuple(usage.get("provider_model_counts", ())),
            scenario_provider_model_counts=tuple(
                usage.get("scenario_provider_model_counts", ())
            ),
            scenario_provider_model_effort_counts=tuple(
                usage.get("scenario_provider_model_effort_counts", ())
            ),
            logical_read_attempts=int(journal.get("logical_read_attempts", 0)),
            logical_write_attempts=int(journal.get("logical_write_attempts", 0)),
            deduplicated_read_attempts=int(
                journal.get("deduplicated_read_attempts", 0)
            ),
            replayed_read_attempts=int(journal.get("replayed_read_attempts", 0)),
            replayed_write_attempts=int(journal.get("replayed_write_attempts", 0)),
            physical_read_executions=int(journal.get("physical_read_executions", 0)),
            physical_write_executions=int(journal.get("physical_write_executions", 0)),
            duplicate_read_physical_executions=int(
                journal.get("duplicate_read_physical_executions", 0)
            ),
            duplicate_write_physical_executions=int(
                journal.get("duplicate_write_physical_executions", 0)
            ),
            uncertain_write_attempts=int(journal.get("uncertain_write_attempts", 0)),
            source_revision_mismatch_count=int(
                journal.get("source_revision_mismatch_count", 0)
            ),
            incomplete_execution_audits=int(
                journal.get("incomplete_execution_audits", 0)
            ),
        )

    async def collect_action(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        usage_request_count_before: int,
        quiescence: QuiescenceConfig,
    ) -> UsageSnapshot:
        began = time.monotonic()
        last_change_at = began
        previous: UsageSnapshot | None = None
        stable = 0
        latest = UsageSnapshot(
            usage_available=self._usage_pool is not None,
            journal_available=self._journal_pool is not None,
        )
        while time.monotonic() - began < quiescence.timeout_seconds:
            latest = await self._snapshot(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                usage_request_count_before=usage_request_count_before,
            )
            if previous == latest:
                stable += 1
            else:
                stable = 0
                last_change_at = time.monotonic()
            elapsed = time.monotonic() - began
            if (
                elapsed >= quiescence.minimum_wait_seconds
                and stable >= quiescence.stable_polls
                and time.monotonic() - last_change_at >= quiescence.quiet_period_seconds
            ):
                return replace(latest, quiesced=True)
            previous = latest
            await asyncio.sleep(quiescence.poll_interval_seconds)
        return replace(latest, quiesced=False)


class WebSocketLike(Protocol):
    subprotocol: str | None

    async def send(self, message: str) -> None: ...

    async def recv(self) -> str | bytes: ...


@dataclass(frozen=True, slots=True)
class ToolCallFingerprint:
    call_id_hash: str
    semantic_fingerprint: str
    tool_name: str
    provider_turn: int | None
    capability_kind: str | None


@dataclass(frozen=True, slots=True)
class ToolResultFingerprint:
    call_id_hash: str
    semantic_fingerprint: str | None
    tool_name: str
    status: str
    output_fingerprint: str


@dataclass(frozen=True, slots=True)
class QualityEvidence:
    """Privacy-safe evidence behind deterministic quality assertions."""

    answer_document_events: int = 0
    required_answer_checks: int = 0
    required_answer_matches: int = 0
    forbidden_answer_checks: int = 0
    forbidden_answer_matches: int = 0
    attribution_claims: int = 0
    verified_claims: int = 0
    attribution_sources: int = 0
    attribution_errors: int = 0
    proposal_refs: int = 0
    verification_passed_events: int = 0
    verification_nonpassing_events: int = 0
    tool_result_errors: int = 0
    unmatched_tool_calls: int = 0

    def public_dict(self) -> JsonObject:
        return {
            "answer_document_events": self.answer_document_events,
            "required_answer_checks": self.required_answer_checks,
            "required_answer_matches": self.required_answer_matches,
            "forbidden_answer_checks": self.forbidden_answer_checks,
            "forbidden_answer_matches": self.forbidden_answer_matches,
            "attribution_claims": self.attribution_claims,
            "verified_claims": self.verified_claims,
            "attribution_sources": self.attribution_sources,
            "attribution_errors": self.attribution_errors,
            "proposal_refs": self.proposal_refs,
            "verification_passed_events": self.verification_passed_events,
            "verification_nonpassing_events": self.verification_nonpassing_events,
            "tool_result_errors": self.tool_result_errors,
            "unmatched_tool_calls": self.unmatched_tool_calls,
        }


@dataclass(frozen=True, slots=True)
class StepObservation:
    case_id: str
    step_id: str
    arm_id: Literal["old", "new"]
    repetition: int
    warmup: bool
    measured: bool
    weight: float
    session_id: str
    run_id: str | None
    client_turn_id: str
    started_at: str
    terminal_at: str | None
    terminal_event: str | None
    e2e_ms: float | None
    ttft_ms: float | None
    run_started_ms: float | None
    event_counts: tuple[tuple[str, int], ...]
    runtime_sequences: tuple[int, ...]
    persisted_global_sequences: tuple[int, ...]
    tool_calls: tuple[ToolCallFingerprint, ...]
    tool_results: tuple[ToolResultFingerprint, ...]
    permission_requests: int
    permission_resolutions_sent: int
    answer_fingerprint: str | None
    sentinel_hits: tuple[str, ...]
    terminal_contract_ok: bool
    runtime_sequence_ok: bool
    global_sequence_ok: bool
    quality_ok: bool
    quality_failures: tuple[str, ...]
    quality_evidence: QualityEvidence = QualityEvidence()
    usage: UsageSnapshot = UsageSnapshot()
    provider_attempts: ProviderAttemptEvidence = ProviderAttemptEvidence()
    accounting_barrier: AccountingBarrierEvidence = AccountingBarrierEvidence()
    interaction_source_hash: str | None = None
    expected_active_tip_hash: str | None = None
    error_code: str | None = None
    first_tool_result_ms: float | None = None
    first_text_after_result_ms: float | None = None
    permission_resume_ms: float | None = None

    @property
    def successful(self) -> bool:
        return (
            self.error_code is None
            and self.terminal_contract_ok
            and self.runtime_sequence_ok
            and self.global_sequence_ok
            and self.quality_ok
            and not self.sentinel_hits
            and self.e2e_ms is not None
        )

    @property
    def execution_audit_complete(self) -> bool:
        return (
            self.usage.journal_available
            and self.usage.quiesced
            and self.usage.incomplete_execution_audits == 0
            and self.usage.logical_read_attempts + self.usage.logical_write_attempts
            == len(self.tool_calls)
        )

    def public_dict(self) -> JsonObject:
        return {
            "schema_version": SCHEMA_VERSION,
            "case_id": self.case_id,
            "step_id": self.step_id,
            "arm": self.arm_id,
            "repetition": self.repetition,
            "warmup": self.warmup,
            "measured": self.measured,
            "weight": self.weight,
            "session_id": self.session_id,
            "run_id": self.run_id,
            "client_turn_id": self.client_turn_id,
            "interaction_source_hash": self.interaction_source_hash,
            "expected_active_tip_hash": self.expected_active_tip_hash,
            "started_at": self.started_at,
            "terminal_at": self.terminal_at,
            "terminal_event": self.terminal_event,
            "e2e_ms": self.e2e_ms,
            "ttft_ms": self.ttft_ms,
            "run_started_ms": self.run_started_ms,
            "first_tool_result_ms": self.first_tool_result_ms,
            "first_text_after_result_ms": self.first_text_after_result_ms,
            "permission_resume_ms": self.permission_resume_ms,
            "event_counts": dict(self.event_counts),
            "runtime_sequences": list(self.runtime_sequences),
            "persisted_global_sequences": list(self.persisted_global_sequences),
            "tool_calls": [
                {
                    "call_id_hash": item.call_id_hash,
                    "semantic_fingerprint": item.semantic_fingerprint,
                    "tool_name": item.tool_name,
                    "provider_turn": item.provider_turn,
                    "capability_kind": item.capability_kind,
                }
                for item in self.tool_calls
            ],
            "tool_results": [
                {
                    "call_id_hash": item.call_id_hash,
                    "semantic_fingerprint": item.semantic_fingerprint,
                    "tool_name": item.tool_name,
                    "status": item.status,
                    "output_fingerprint": item.output_fingerprint,
                }
                for item in self.tool_results
            ],
            "permission_requests": self.permission_requests,
            "permission_resolutions_sent": self.permission_resolutions_sent,
            "answer_fingerprint": self.answer_fingerprint,
            "sentinel_hits": list(self.sentinel_hits),
            "terminal_contract_ok": self.terminal_contract_ok,
            "runtime_sequence_ok": self.runtime_sequence_ok,
            "global_sequence_ok": self.global_sequence_ok,
            "quality_ok": self.quality_ok,
            "quality_failures": list(self.quality_failures),
            "quality_evidence": self.quality_evidence.public_dict(),
            "successful": self.successful,
            "provider_attempts": self.provider_attempts.public_dict(),
            "accounting_barrier": self.accounting_barrier.public_dict(),
            "usage": {
                "usage_available": self.usage.usage_available,
                "journal_available": self.usage.journal_available,
                "quiesced": self.usage.quiesced,
                "provider_requests": self.usage.provider_requests,
                "input_tokens": self.usage.input_tokens,
                "cached_input_tokens": self.usage.cached_input_tokens,
                "output_tokens": self.usage.output_tokens,
                "reasoning_tokens": self.usage.reasoning_tokens,
                "calculated_cost_nano_usd": self.usage.calculated_cost_nano_usd,
                "unattributed_usage_requests": (self.usage.unattributed_usage_requests),
                "scenario_counts": dict(self.usage.scenario_counts),
                "scenario_input_tokens": dict(self.usage.scenario_input_tokens),
                "scenario_cached_input_tokens": dict(
                    self.usage.scenario_cached_input_tokens
                ),
                "scenario_output_tokens": dict(self.usage.scenario_output_tokens),
                "scenario_reasoning_tokens": dict(
                    self.usage.scenario_reasoning_tokens
                ),
                "provider_model_counts": dict(self.usage.provider_model_counts),
                "scenario_provider_model_counts": dict(
                    self.usage.scenario_provider_model_counts
                ),
                "scenario_provider_model_effort_counts": dict(
                    self.usage.scenario_provider_model_effort_counts
                ),
                "logical_read_attempts": self.usage.logical_read_attempts,
                "logical_write_attempts": self.usage.logical_write_attempts,
                "deduplicated_read_attempts": (self.usage.deduplicated_read_attempts),
                "replayed_read_attempts": self.usage.replayed_read_attempts,
                "replayed_write_attempts": self.usage.replayed_write_attempts,
                "physical_read_executions": self.usage.physical_read_executions,
                "physical_write_executions": self.usage.physical_write_executions,
                "duplicate_read_physical_executions": (
                    self.usage.duplicate_read_physical_executions
                ),
                "duplicate_write_physical_executions": (
                    self.usage.duplicate_write_physical_executions
                ),
                "uncertain_write_attempts": self.usage.uncertain_write_attempts,
                "source_revision_mismatch_count": (
                    self.usage.source_revision_mismatch_count
                ),
                "incomplete_execution_audits": (self.usage.incomplete_execution_audits),
                "execution_audit_complete": self.execution_audit_complete,
                "provider_usage_complete": self.usage.provider_usage_complete,
            },
            "error_code": self.error_code,
        }


def _runtime_sequence_valid(
    sequences: Sequence[int],
    *,
    start_sequences: Sequence[int],
    terminal_sequences: Sequence[int],
) -> bool:
    if not sequences or len(start_sequences) != 1 or len(terminal_sequences) != 1:
        return False
    ordered = list(sequences)
    return (
        ordered[0] == 0
        and ordered == list(range(ordered[-1] + 1))
        and start_sequences[0] == 0
        and terminal_sequences[0] == ordered[-1]
    )


def _persisted_global_sequence_valid(values: Sequence[int]) -> bool:
    return bool(values) and list(values) == sorted(set(values))


def _tool_call_fingerprint(event: Mapping[str, Any]) -> ToolCallFingerprint:
    name = str(event.get("tool_name") or "unknown")
    provider_turn = event.get("provider_turn")
    turn = provider_turn if isinstance(provider_turn, int) else None
    arguments = event.get("arguments")
    argument_hash = _json_fingerprint(arguments if isinstance(arguments, dict) else {})
    semantic = _json_fingerprint([name, argument_hash])
    display = event.get("display")
    capability = (
        str(display.get("capability_kind"))
        if isinstance(display, dict) and display.get("capability_kind") is not None
        else None
    )
    return ToolCallFingerprint(
        call_id_hash=_sha256_text(str(event.get("call_id") or "")),
        semantic_fingerprint=semantic,
        tool_name=name,
        provider_turn=turn,
        capability_kind=capability,
    )


def _count_typed_nodes(value: Any, *, node_type: str) -> int:
    if isinstance(value, Mapping):
        count = int(value.get("type") == node_type)
        return count + sum(
            _count_typed_nodes(item, node_type=node_type) for item in value.values()
        )
    if isinstance(value, list | tuple):
        return sum(_count_typed_nodes(item, node_type=node_type) for item in value)
    return 0


def _quality_failures(
    expected: ExpectedStep,
    *,
    terminal_event: str | None,
    tool_calls: Sequence[ToolCallFingerprint],
    tool_results: Sequence[ToolResultFingerprint],
    permission_requests: int,
    retrieval_events: int,
    evidence: QualityEvidence,
) -> tuple[str, ...]:
    failures: list[str] = []
    expected_terminal = {
        "completed": "run_completed",
        "failed": "run_failed",
        "either": terminal_event,
    }[expected.terminal]
    if terminal_event != expected_terminal:
        failures.append("unexpected_terminal")
    if len(tool_calls) < expected.min_tool_calls:
        failures.append("too_few_tool_calls")
    if (
        expected.max_tool_calls is not None
        and len(tool_calls) > expected.max_tool_calls
    ):
        failures.append("too_many_tool_calls")
    if permission_requests < expected.min_permission_requests:
        failures.append("too_few_permission_requests")
    if retrieval_events < expected.min_retrieval_events:
        failures.append("too_few_retrieval_events")
    if (
        expected.max_retrieval_events is not None
        and retrieval_events > expected.max_retrieval_events
    ):
        failures.append("too_many_retrieval_events")
    names = {item.tool_name for item in tool_calls}
    if set(expected.required_tools) - names:
        failures.append("required_tool_missing")
    if set(expected.forbidden_tools) & names:
        failures.append("forbidden_tool_called")
    successful_names = {
        item.tool_name for item in tool_results if item.status == "success"
    }
    if set(expected.required_successful_tools) - successful_names:
        failures.append("required_tool_did_not_succeed")
    if (
        expected.max_tool_result_errors is not None
        and evidence.tool_result_errors > expected.max_tool_result_errors
    ):
        failures.append("too_many_tool_result_errors")
    if expected.require_tool_result_for_every_call and evidence.unmatched_tool_calls:
        failures.append("tool_call_without_result")
    if terminal_event == "run_completed" and evidence.answer_document_events != 1:
        failures.append("answer_document_count_mismatch")
    if evidence.required_answer_matches < evidence.required_answer_checks:
        failures.append("required_answer_fact_missing")
    if evidence.forbidden_answer_matches:
        failures.append("forbidden_answer_fact_present")
    if evidence.attribution_claims < expected.min_attributed_claims:
        failures.append("too_few_attributed_claims")
    if evidence.verified_claims < expected.min_verified_claims:
        failures.append("too_few_verified_claims")
    if evidence.attribution_sources < expected.min_attribution_sources:
        failures.append("too_few_attribution_sources")
    if (
        expected.max_attribution_errors is not None
        and evidence.attribution_errors > expected.max_attribution_errors
    ):
        failures.append("too_many_attribution_errors")
    if evidence.proposal_refs < expected.min_proposal_refs:
        failures.append("proposal_reference_missing")
    if expected.require_verification_passed and (
        evidence.verification_passed_events < 1
        or evidence.verification_nonpassing_events > 0
    ):
        failures.append("verification_not_passed")
    return tuple(failures)


async def _recv_json(ws: WebSocketLike, *, timeout_seconds: float) -> JsonObject:
    raw = await asyncio.wait_for(ws.recv(), timeout=timeout_seconds)
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    if not isinstance(raw, str):
        raise ProtocolError("non-text WebSocket frame")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError("invalid JSON WebSocket frame") from exc
    if not isinstance(value, dict):
        raise ProtocolError("WebSocket frame must be a JSON object")
    return value


async def wait_for_subscription_ready(
    ws: WebSocketLike,
    *,
    session_id: str,
    access_token: str,
    timeout_seconds: float,
) -> None:
    await ws.send(
        _canonical_json(
            {
                "op": "subscribe",
                "session_id": session_id,
                "after_seq": 0,
                "access_token": access_token,
                "capabilities": ["work_activity"],
            }
        )
    )
    replay = state = False
    deadline = time.monotonic() + timeout_seconds
    while not (replay and state):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProtocolError("subscription readiness timed out")
        message = await _recv_json(ws, timeout_seconds=remaining)
        message_type = message.get("type")
        if message_type == "error":
            raise ProtocolError("server rejected subscription")
        if message_type == "replay_complete":
            replay = True
        elif message_type == "session_state":
            if message.get("session_id") != session_id:
                raise ProtocolError("session_state belongs to another session")
            state = True


async def collect_step(
    ws: WebSocketLike,
    *,
    case: BenchmarkCase,
    step: CaseStep,
    arm_id: Literal["old", "new"],
    repetition: int,
    warmup: bool,
    session_id: str,
    model_profile_id: str,
    interaction_id: str | None,
    expected_active_tip_interaction_id: str | None,
    timeout_seconds: float,
    terminal_grace_ms: int = 0,
    monotonic_ns: Callable[[], int] = time.monotonic_ns,
) -> StepObservation:
    client_turn_id = str(uuid.uuid4())
    started_wall = _utc_now()
    started_ns = monotonic_ns()
    op: JsonObject = {
        "op": "user_turn",
        "query": step.query,
        "model_profile_id": model_profile_id,
        "enable_web_search": step.enable_web_search,
        "mode": step.mode,
        "client_turn_id": client_turn_id,
        "client_sent_at_ms": int(time.time() * 1000),
    }
    if step.current_route is not None:
        op["current_route"] = step.current_route
    if step.active_ledger_id is not None:
        op["active_ledger_id"] = step.active_ledger_id
    if interaction_id is not None:
        op["interaction_id"] = interaction_id
    if expected_active_tip_interaction_id is not None:
        op["expected_active_tip_interaction_id"] = expected_active_tip_interaction_id
    await ws.send(_canonical_json(op))

    event_counts: Counter[str] = Counter()
    runtime_sequences: list[int] = []
    global_sequences: list[int] = []
    start_sequences: list[int] = []
    terminal_sequences: list[int] = []
    tool_calls: list[ToolCallFingerprint] = []
    tool_by_call_hash: dict[str, ToolCallFingerprint] = {}
    tool_results: list[ToolResultFingerprint] = []
    permissions = permission_sent = 0
    resolved_permissions: set[str] = set()
    answer_hash: str | None = None
    sentinel_hits: set[str] = set()
    run_id: str | None = None
    terminal_event: str | None = None
    terminal_at: datetime | None = None
    terminal_ns: int | None = None
    first_text_ns: int | None = None
    first_tool_result_ns: int | None = None
    first_text_after_result_ns: int | None = None
    permission_sent_ns: int | None = None
    permission_resume_ns: int | None = None
    run_started_ns: int | None = None
    final_answer_text = ""
    answer_document_events = 0
    attribution_claims = 0
    verified_claims = 0
    attribution_sources = 0
    attribution_errors = 0
    proposal_refs = 0
    verification_passed_events = 0
    verification_nonpassing_events = 0
    provider_attempts = ProviderAttemptEvidence()
    deadline = time.monotonic() + timeout_seconds
    # Realtime reasoning is deliberately delivered twice by the production
    # actor: first as a cursor-free ``transient_event`` for low TTFT, then as a
    # durable ``event`` with the same run-local sequence. Treat those two
    # envelopes as one logical runtime event while still collecting the durable
    # global cursor.
    logical_events: dict[int, str] = {}
    logical_payloads: dict[int, str] = {}
    envelope_kinds: dict[int, set[str]] = defaultdict(set)

    while terminal_event is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProtocolError("turn timed out before terminal")
        message = await _recv_json(ws, timeout_seconds=remaining)
        message_type = message.get("type")
        if message_type == "error":
            raise ProtocolError("server error during turn")
        if message_type not in {"event", "transient_event"}:
            continue
        data = message.get("data")
        if not isinstance(data, dict):
            raise ProtocolError("runtime envelope data must be an object")
        event_name = data.get("event")
        candidate_run = data.get("run_id")
        sequence = data.get("sequence")
        if not isinstance(event_name, str) or not isinstance(candidate_run, str):
            raise ProtocolError("runtime event lacks event/run_id")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise ProtocolError("runtime event has invalid sequence")
        if run_id is None:
            run_id = candidate_run
        if candidate_run != run_id:
            continue
        observed_ns = monotonic_ns()
        known_name = logical_events.get(sequence)
        if known_name is not None and known_name != event_name:
            raise ProtocolError("one runtime sequence identified different events")
        payload_fingerprint = _json_fingerprint(data)
        if (
            sequence in logical_payloads
            and logical_payloads[sequence] != payload_fingerprint
        ):
            raise ProtocolError("transient and persisted event payloads diverged")
        if message_type in envelope_kinds[sequence]:
            raise ProtocolError("duplicate runtime envelope for one sequence")
        envelope_kinds[sequence].add(message_type)
        if message_type == "event":
            global_seq = message.get("seq")
            if isinstance(global_seq, bool) or not isinstance(global_seq, int):
                raise ProtocolError("persisted runtime event lacks global seq")
            global_sequences.append(global_seq)
        if known_name is not None:
            continue
        logical_events[sequence] = event_name
        logical_payloads[sequence] = payload_fingerprint
        event_counts[event_name] += 1
        runtime_sequences.append(sequence)
        if (
            permission_sent_ns is not None
            and permission_resume_ns is None
            and event_name != "tool_permission_request"
        ):
            permission_resume_ns = observed_ns
        if event_name == "run_started":
            start_sequences.append(sequence)
            run_started_ns = run_started_ns or observed_ns
        if event_name in TEXT_FIRST_EVENTS and first_text_ns is None:
            first_text_ns = observed_ns
        if (
            event_name in TEXT_FIRST_EVENTS
            and first_tool_result_ns is not None
            and first_text_after_result_ns is None
        ):
            first_text_after_result_ns = observed_ns
        if event_name == "tool_call":
            item = _tool_call_fingerprint(data)
            tool_calls.append(item)
            tool_by_call_hash[item.call_id_hash] = item
        elif event_name == "tool_result":
            call_hash = _sha256_text(str(data.get("call_id") or ""))
            call = tool_by_call_hash.get(call_hash)
            tool_results.append(
                ToolResultFingerprint(
                    call_id_hash=call_hash,
                    semantic_fingerprint=(
                        call.semantic_fingerprint if call is not None else None
                    ),
                    tool_name=str(data.get("tool_name") or "unknown"),
                    status=str(data.get("status") or "unknown"),
                    output_fingerprint=_json_fingerprint(data.get("output")),
                )
            )
            if data.get("status") == "success" and first_tool_result_ns is None:
                first_tool_result_ns = observed_ns
        elif event_name == "tool_permission_request":
            permissions += 1
            raw_call_id = str(data.get("call_id") or "")
            if not raw_call_id:
                raise ProtocolError("permission request lacks call_id")
            if raw_call_id not in resolved_permissions:
                if step.permission_decision == "none":
                    raise ProtocolError("unexpected tool permission request")
                await ws.send(
                    _canonical_json(
                        {
                            "op": "tool_permission",
                            "call_id": raw_call_id,
                            "approved": step.permission_decision == "approve",
                        }
                    )
                )
                permission_sent_ns = monotonic_ns()
                resolved_permissions.add(raw_call_id)
                permission_sent += 1
        elif event_name == "verification":
            if data.get("status") == "passed":
                verification_passed_events += 1
            else:
                verification_nonpassing_events += 1
        if event_name == "answer_document":
            answer_document_events += 1
            document = data.get("document")
            if isinstance(document, Mapping):
                plain_text = document.get("plain_text")
                final_answer_text = plain_text if isinstance(plain_text, str) else ""
                proposal_refs = _count_typed_nodes(document, node_type="proposal_ref")
                answer_hash = _json_fingerprint(document)
            attribution = data.get("attribution")
            if isinstance(attribution, Mapping):
                claims = attribution.get("claims")
                attribution_claims = len(claims) if isinstance(claims, list) else 0
                sources = attribution.get("sources")
                attribution_sources = len(sources) if isinstance(sources, list) else 0
                assessments = attribution.get("assessments")
                verified_claims = (
                    sum(
                        1
                        for item in assessments
                        if isinstance(item, Mapping)
                        and item.get("authoritative", True) is True
                        and item.get("status")
                        in {
                            "verified_direct",
                            "verified_derived",
                            "supported_external",
                        }
                    )
                    if isinstance(assessments, list)
                    else 0
                )
                issues = attribution.get("issues")
                attribution_errors = (
                    sum(
                        1
                        for item in issues
                        if isinstance(item, Mapping) and item.get("severity") == "error"
                    )
                    if isinstance(issues, list)
                    else 0
                )
        if event_name in ANSWER_BEARING_EVENTS:
            serialized = _canonical_json(data)
            if answer_hash is None:
                answer_hash = _sha256_text(serialized)
            for sentinel in case.forbidden_sentinels:
                if sentinel in serialized:
                    sentinel_hits.add(_sha256_text(sentinel))
        if event_name in TERMINAL_EVENTS:
            provider_attempt_payload: Any
            terminal_usage_payload: Any
            if event_name == "run_completed":
                output = data.get("output")
                provider_attempt_payload = (
                    output.get("provider_attempts")
                    if isinstance(output, Mapping)
                    else None
                )
                terminal_usage_payload = (
                    output.get("usage") if isinstance(output, Mapping) else None
                )
            else:
                provider_attempt_payload = data.get("provider_attempts")
                terminal_usage_payload = data.get("usage")
            provider_attempts = _provider_attempt_evidence(
                provider_attempt_payload,
                terminal_usage=terminal_usage_payload,
            )
            terminal_event = event_name
            terminal_sequences.append(sequence)
            terminal_ns = observed_ns
            terminal_at = _utc_now()

    # Terminal is a barrier. A bounded grace read detects a late same-run event;
    # cancellation of recv is supported by the production websockets client.
    if terminal_grace_ms > 0:
        grace_deadline = time.monotonic() + terminal_grace_ms / 1000
        while (remaining := grace_deadline - time.monotonic()) > 0:
            try:
                late = await _recv_json(ws, timeout_seconds=remaining)
            except TimeoutError:
                break
            if late.get("type") not in {"event", "transient_event"}:
                continue
            data = late.get("data")
            if not isinstance(data, dict) or data.get("run_id") != run_id:
                continue
            name = str(data.get("event") or "unknown")
            sequence = data.get("sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int):
                raise ProtocolError("late runtime event has invalid sequence")
            known_name = logical_events.get(sequence)
            if known_name is not None and known_name != name:
                raise ProtocolError("one runtime sequence identified different events")
            payload_fingerprint = _json_fingerprint(data)
            if (
                sequence in logical_payloads
                and logical_payloads[sequence] != payload_fingerprint
            ):
                raise ProtocolError("transient and persisted event payloads diverged")
            late_kind = str(late["type"])
            if late_kind in envelope_kinds[sequence]:
                raise ProtocolError("duplicate runtime envelope for one sequence")
            envelope_kinds[sequence].add(late_kind)
            if late_kind == "event":
                global_seq = late.get("seq")
                if isinstance(global_seq, bool) or not isinstance(global_seq, int):
                    raise ProtocolError("persisted runtime event lacks global seq")
                global_sequences.append(global_seq)
            if known_name is None:
                logical_events[sequence] = name
                logical_payloads[sequence] = payload_fingerprint
                event_counts[name] += 1
                runtime_sequences.append(sequence)

    expected = step.expected.for_arm(arm_id)
    result_call_ids = {item.call_id_hash for item in tool_results}
    quality_evidence = QualityEvidence(
        answer_document_events=answer_document_events,
        required_answer_checks=(
            len(expected.answer_must_contain) + len(expected.answer_must_match_regex)
        ),
        required_answer_matches=sum(
            needle in final_answer_text for needle in expected.answer_must_contain
        )
        + sum(
            re.search(pattern, final_answer_text) is not None
            for pattern in expected.answer_must_match_regex
        ),
        forbidden_answer_checks=(
            len(expected.answer_must_not_contain)
            + len(expected.answer_must_not_match_regex)
        ),
        forbidden_answer_matches=sum(
            needle in final_answer_text for needle in expected.answer_must_not_contain
        )
        + sum(
            re.search(pattern, final_answer_text) is not None
            for pattern in expected.answer_must_not_match_regex
        ),
        attribution_claims=attribution_claims,
        verified_claims=verified_claims,
        attribution_sources=attribution_sources,
        attribution_errors=attribution_errors,
        proposal_refs=proposal_refs,
        verification_passed_events=verification_passed_events,
        verification_nonpassing_events=verification_nonpassing_events,
        tool_result_errors=sum(item.status != "success" for item in tool_results),
        unmatched_tool_calls=sum(
            item.call_id_hash not in result_call_ids for item in tool_calls
        ),
    )
    quality = _quality_failures(
        expected,
        terminal_event=terminal_event,
        tool_calls=tool_calls,
        tool_results=tool_results,
        permission_requests=permissions,
        retrieval_events=event_counts["retrieval"],
        evidence=quality_evidence,
    )
    e2e_ms = (
        round((terminal_ns - started_ns) / 1_000_000, 3)
        if terminal_ns is not None
        else None
    )
    ttft_ms = (
        round((first_text_ns - started_ns) / 1_000_000, 3)
        if first_text_ns is not None
        else None
    )
    started_event_ms = (
        round((run_started_ns - started_ns) / 1_000_000, 3)
        if run_started_ns is not None
        else None
    )
    first_tool_result_ms = (
        round((first_tool_result_ns - started_ns) / 1_000_000, 3)
        if first_tool_result_ns is not None
        else None
    )
    first_text_after_result_ms = (
        round((first_text_after_result_ns - started_ns) / 1_000_000, 3)
        if first_text_after_result_ns is not None
        else None
    )
    permission_resume_ms = (
        round((permission_resume_ns - permission_sent_ns) / 1_000_000, 3)
        if permission_resume_ns is not None and permission_sent_ns is not None
        else None
    )
    weight = case.weight / case.measured_step_count if step.measured else 0.0
    terminal_contract = (
        event_counts["run_started"] == 1
        and sum(event_counts[name] for name in TERMINAL_EVENTS) == 1
    )
    return StepObservation(
        case_id=case.case_id,
        step_id=step.step_id,
        arm_id=arm_id,
        repetition=repetition,
        warmup=warmup,
        measured=step.measured,
        weight=weight,
        session_id=session_id,
        run_id=run_id,
        client_turn_id=client_turn_id,
        started_at=_iso(started_wall),
        terminal_at=_iso(terminal_at) if terminal_at else None,
        terminal_event=terminal_event,
        e2e_ms=e2e_ms,
        ttft_ms=ttft_ms,
        run_started_ms=started_event_ms,
        first_tool_result_ms=first_tool_result_ms,
        first_text_after_result_ms=first_text_after_result_ms,
        permission_resume_ms=permission_resume_ms,
        event_counts=tuple(sorted(event_counts.items())),
        runtime_sequences=tuple(runtime_sequences),
        persisted_global_sequences=tuple(global_sequences),
        tool_calls=tuple(tool_calls),
        tool_results=tuple(tool_results),
        permission_requests=permissions,
        permission_resolutions_sent=permission_sent,
        answer_fingerprint=answer_hash,
        sentinel_hits=tuple(sorted(sentinel_hits)),
        terminal_contract_ok=terminal_contract,
        runtime_sequence_ok=_runtime_sequence_valid(
            runtime_sequences,
            start_sequences=start_sequences,
            terminal_sequences=terminal_sequences,
        ),
        global_sequence_ok=_persisted_global_sequence_valid(global_sequences),
        quality_ok=not quality,
        quality_failures=quality,
        quality_evidence=quality_evidence,
        provider_attempts=provider_attempts,
        interaction_source_hash=(
            _sha256_text(interaction_id) if interaction_id is not None else None
        ),
        expected_active_tip_hash=(
            _sha256_text(expected_active_tip_interaction_id)
            if expected_active_tip_interaction_id is not None
            else None
        ),
    )


@asynccontextmanager
async def connect_websocket(
    url: str, *, timeout_seconds: float
) -> AsyncIterator[WebSocketLike]:
    try:
        from websockets.asyncio.client import connect
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise PreflightError("websockets>=15 is required for the live runner") from exc
    async with connect(
        url,
        subprotocols=[WS_SUBPROTOCOL],
        open_timeout=timeout_seconds,
        close_timeout=5,
        max_size=32 * 1024 * 1024,
        ping_interval=20,
        ping_timeout=20,
    ) as ws:
        if ws.subprotocol != WS_SUBPROTOCOL:
            raise ProtocolError("server did not negotiate vestry.v1")
        yield ws


async def _health_check(arm: ArmConfig, *, timeout_seconds: float) -> None:
    try:
        import httpx
    except ImportError as exc:  # pragma: no cover - project dependency
        raise PreflightError("httpx is required for health checks") from exc
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.get(_http_url(arm.base_url, "/health"))
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        raise PreflightError(f"{arm.arm_id} health check failed") from exc
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise PreflightError(f"{arm.arm_id} health is not ok")
    if payload.get("ledger_db_ok") is not True:
        raise PreflightError(f"{arm.arm_id} ledger database is not healthy")
    if payload.get("desktop_build_id") != arm.runtime_sha:
        raise PreflightError(
            f"{arm.arm_id} deployment identity does not match runtime_sha"
        )


async def _wait_for_interaction(
    arm: ArmConfig,
    *,
    token: str,
    session_id: str,
    run_id: str,
    timeout_seconds: float,
) -> None:
    import httpx

    deadline = time.monotonic() + timeout_seconds
    url = _http_url(arm.base_url, f"/agents/sessions/{session_id}/history")
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=min(10.0, timeout_seconds)) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(url, headers=headers, params={"limit": 100})
                if response.status_code == 200:
                    rows = response.json()
                    if isinstance(rows, list) and any(
                        isinstance(row, dict) and row.get("id") == run_id
                        for row in rows
                    ):
                        return
            except Exception:
                pass
            await asyncio.sleep(0.2)
    raise ProtocolError("completed interaction did not become readable")


def _accounting_barrier_complete(
    payload: Mapping[str, Any], *, run_id: str, session_id: str
) -> bool:
    if payload.get("contract_version") != ACCOUNTING_BARRIER_CONTRACT_VERSION:
        raise ProtocolError("accounting barrier contract version is invalid")
    if (
        payload.get("contract_fingerprint")
        != ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT
    ):
        raise ProtocolError("accounting barrier contract fingerprint is invalid")
    if payload.get("run_id") != run_id:
        raise ProtocolError("accounting barrier belongs to another run")
    if payload.get("session_id") != session_id:
        raise ProtocolError("accounting barrier belongs to another session")
    if payload.get("terminal_event") not in TERMINAL_EVENTS:
        raise ProtocolError("accounting barrier terminal event is invalid")
    sealed = payload.get("sealed")
    if not isinstance(sealed, bool):
        raise ProtocolError("accounting barrier sealed flag is invalid")
    quiescent = payload.get("quiescent")
    if not isinstance(quiescent, bool):
        raise ProtocolError("accounting barrier quiescent flag is invalid")
    counters: dict[str, int] = {}
    for field in (
        "expected_jobs",
        "registered_jobs",
        "terminal_jobs",
        "failed_jobs",
        "cancelled_jobs",
    ):
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ProtocolError(f"accounting barrier {field} is invalid")
        counters[field] = value
    if counters["failed_jobs"]:
        raise ProtocolError("post-turn accounting task failed")
    if counters["cancelled_jobs"]:
        raise ProtocolError("post-turn accounting task was cancelled")
    if counters["terminal_jobs"] > counters["registered_jobs"]:
        raise ProtocolError("accounting barrier terminal count exceeds registration")
    if counters["registered_jobs"] > counters["expected_jobs"]:
        raise ProtocolError("accounting barrier registration exceeds expectation")

    manifest_fingerprint = payload.get("manifest_fingerprint")
    if not isinstance(manifest_fingerprint, str) or not re.fullmatch(
        r"sha256:[0-9a-f]{64}", manifest_fingerprint
    ):
        raise ProtocolError("accounting barrier manifest fingerprint is invalid")
    updated_at = payload.get("updated_at")
    if not isinstance(updated_at, str):
        raise ProtocolError("accounting barrier updated_at is invalid")
    try:
        datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProtocolError("accounting barrier updated_at is invalid") from exc

    raw_summaries = payload.get("job_kind_summaries")
    if not isinstance(raw_summaries, Mapping) or not all(
        isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,95}", key)
        for key in raw_summaries
    ):
        raise ProtocolError("accounting barrier job-kind summaries are invalid")
    summary_totals: Counter[str] = Counter()
    for summary in raw_summaries.values():
        if not isinstance(summary, Mapping):
            raise ProtocolError("accounting barrier job-kind summary is invalid")
        if set(summary) != {
            "expected_jobs",
            "registered_jobs",
            "terminal_jobs",
            "failed_jobs",
            "cancelled_jobs",
        }:
            raise ProtocolError(
                "accounting barrier job-kind summary fields are invalid"
            )
        for field in (
            "expected_jobs",
            "registered_jobs",
            "terminal_jobs",
            "failed_jobs",
            "cancelled_jobs",
        ):
            value = summary.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ProtocolError(
                    f"accounting barrier job-kind {field} is invalid"
                )
            summary_totals[field] += value
    if any(summary_totals[field] != counters[field] for field in counters):
        raise ProtocolError("accounting barrier job-kind totals do not reconcile")

    computed_quiescent = bool(
        sealed
        and counters["expected_jobs"]
        == counters["registered_jobs"]
        == counters["terminal_jobs"]
        and counters["failed_jobs"] == 0
        and counters["cancelled_jobs"] == 0
    )
    if quiescent is not computed_quiescent:
        raise ProtocolError("accounting barrier quiescent projection is inconsistent")
    return computed_quiescent


def _accounting_barrier_evidence(
    payload: Mapping[str, Any], *, run_id: str, session_id: str
) -> AccountingBarrierEvidence:
    if not _accounting_barrier_complete(
        payload,
        run_id=run_id,
        session_id=session_id,
    ):
        raise ProtocolError("accounting barrier is not quiescent")
    summaries = payload["job_kind_summaries"]
    assert isinstance(summaries, Mapping)
    return AccountingBarrierEvidence(
        available=True,
        contract_version=str(payload["contract_version"]),
        contract_fingerprint=str(payload["contract_fingerprint"]),
        terminal_event=str(payload["terminal_event"]),
        expected_jobs=int(payload["expected_jobs"]),
        registered_jobs=int(payload["registered_jobs"]),
        terminal_jobs=int(payload["terminal_jobs"]),
        failed_jobs=int(payload["failed_jobs"]),
        cancelled_jobs=int(payload["cancelled_jobs"]),
        manifest_fingerprint=str(payload["manifest_fingerprint"]),
        job_kind_expected_counts=tuple(
            sorted(
                (str(kind), int(summary["expected_jobs"]))
                for kind, summary in summaries.items()
            )
        ),
        job_kind_terminal_counts=tuple(
            sorted(
                (str(kind), int(summary["terminal_jobs"]))
                for kind, summary in summaries.items()
            )
        ),
    )


async def _wait_for_run_accounting_barrier(
    arm: ArmConfig,
    *,
    token: str,
    session_id: str,
    run_id: str,
    timeout_seconds: float,
) -> AccountingBarrierEvidence:
    """Wait for a sealed, run-owned accounting frontier before reading usage."""

    import httpx

    deadline = time.monotonic() + timeout_seconds
    url = _http_url(arm.base_url, f"/agents/runs/{run_id}/accounting-barrier")
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=min(10.0, timeout_seconds)) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(url, headers=headers)
                if response.status_code == 200:
                    payload = response.json()
                    if not isinstance(payload, dict):
                        raise ProtocolError("accounting barrier payload is invalid")
                    if _accounting_barrier_complete(
                        payload, run_id=run_id, session_id=session_id
                    ):
                        return _accounting_barrier_evidence(
                            payload,
                            run_id=run_id,
                            session_id=session_id,
                        )
            except ProtocolError:
                raise
            except Exception:
                pass
            await asyncio.sleep(0.2)
    raise ProtocolError("run accounting barrier did not seal and reconcile")


@dataclass(frozen=True, slots=True)
class AttemptSpec:
    case: BenchmarkCase
    arm_id: Literal["old", "new"]
    repetition: int
    warmup: bool


def build_alternating_schedule(
    cases: Sequence[BenchmarkCase], *, repetitions: int, warmups: int
) -> tuple[AttemptSpec, ...]:
    schedule: list[AttemptSpec] = []
    for warmup in (True, False):
        count = warmups if warmup else repetitions
        for repetition in range(count):
            for case_index, case in enumerate(cases):
                old_first = (repetition + case_index) % 2 == 0
                order: tuple[Literal["old", "new"], Literal["old", "new"]] = (
                    ("old", "new") if old_first else ("new", "old")
                )
                for arm_id in order:
                    schedule.append(
                        AttemptSpec(
                            case=case,
                            arm_id=arm_id,
                            repetition=repetition,
                            warmup=warmup,
                        )
                    )
    return tuple(schedule)


async def run_attempt(
    spec: AttemptSpec,
    *,
    manifest: SuiteManifest,
    token: str,
    user_id: str | None,
    usage_store: UsageStore | None,
    websocket_connector: Callable[..., Any] = connect_websocket,
    history_waiter: Callable[..., Any] = _wait_for_interaction,
    background_barrier_waiter: Callable[..., Any] = (_wait_for_run_accounting_barrier),
) -> list[StepObservation]:
    arm = manifest.arm(spec.arm_id)
    session_id = str(uuid.uuid4())
    observations: list[StepObservation] = []
    run_ids: dict[str, str] = {}
    async with websocket_connector(
        _ws_url(arm.base_url), timeout_seconds=manifest.health_timeout_seconds
    ) as ws:
        await wait_for_subscription_ready(
            ws,
            session_id=session_id,
            access_token=token,
            timeout_seconds=manifest.health_timeout_seconds,
        )
        for step in spec.case.steps:
            interaction_id = (
                run_ids.get(step.interaction_from_step)
                if step.interaction_from_step
                else None
            )
            expected_tip = (
                run_ids.get(step.expected_active_tip_from_step)
                if step.expected_active_tip_from_step
                else None
            )
            usage_request_count_before = (
                await usage_store.begin_action(user_id=user_id)
                if usage_store is not None and user_id is not None
                else 0
            )
            observation = await collect_step(
                ws,
                case=spec.case,
                step=step,
                arm_id=spec.arm_id,
                repetition=spec.repetition,
                warmup=spec.warmup,
                session_id=session_id,
                model_profile_id=manifest.model_profile_id,
                interaction_id=interaction_id,
                expected_active_tip_interaction_id=expected_tip,
                timeout_seconds=manifest.request_timeout_seconds,
                terminal_grace_ms=manifest.terminal_grace_ms,
            )
            if observation.run_id is None:
                observations.append(observation)
                break
            run_ids[step.step_id] = observation.run_id
            if observation.terminal_event == "run_completed":
                await history_waiter(
                    arm,
                    token=token,
                    session_id=session_id,
                    run_id=observation.run_id,
                    timeout_seconds=manifest.history_poll_timeout_seconds,
                )
                barrier_evidence = await background_barrier_waiter(
                    arm,
                    token=token,
                    session_id=session_id,
                    run_id=observation.run_id,
                    timeout_seconds=manifest.history_poll_timeout_seconds,
                )
                if isinstance(barrier_evidence, AccountingBarrierEvidence):
                    observation = replace(
                        observation,
                        accounting_barrier=barrier_evidence,
                    )
            if usage_store is not None and user_id is not None:
                usage = await usage_store.collect_action(
                    user_id=user_id,
                    session_id=session_id,
                    run_id=observation.run_id,
                    usage_request_count_before=usage_request_count_before,
                    quiescence=manifest.quiescence,
                )
                calculated_cost = manifest.calculated_cost_pricing.calculate_nano_usd(
                    input_tokens=usage.input_tokens,
                    cached_input_tokens=usage.cached_input_tokens,
                    output_tokens=usage.output_tokens,
                )
                usage = replace(
                    usage,
                    calculated_cost_nano_usd=calculated_cost,
                )
                observation = replace(observation, usage=usage)
            observations.append(observation)
            if not step.measured:
                setup_ok = (
                    observation.error_code is None
                    and observation.terminal_contract_ok
                    and observation.runtime_sequence_ok
                    and observation.global_sequence_ok
                    and observation.quality_ok
                    and observation.e2e_ms is not None
                    and (usage_store is None or observation.usage.quiesced)
                )
                if not setup_ok:
                    break
            if observation.terminal_event == "run_completed":
                continue
            if (
                step.expected.for_arm(spec.arm_id).terminal == "failed"
                and observation.quality_ok
            ):
                # Fault cells deliberately continue with a fresh turn after a
                # contractually expected durable failure. No history row is
                # required for the failed interaction.
                continue
            break
    return observations


def _percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return math.nan
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _weighted_percentile(values: Sequence[tuple[float, float]], q: float) -> float:
    usable = sorted((value, weight) for value, weight in values if weight > 0)
    if not usable:
        return math.nan
    total = sum(weight for _, weight in usable)
    target = q * total
    cumulative = 0.0
    for value, weight in usable:
        cumulative += weight
        if cumulative >= target:
            return value
    return usable[-1][0]


def _gain(old: float, new: float) -> float:
    if not math.isfinite(old) or not math.isfinite(new) or old <= 0:
        return math.nan
    return 1.0 - new / old


@dataclass(frozen=True, slots=True)
class ObservationPair:
    old: StepObservation
    new: StepObservation

    @property
    def weight(self) -> float:
        return self.old.weight


def _paired_observations(
    observations: Sequence[StepObservation],
) -> tuple[list[ObservationPair], JsonObject]:
    cells: dict[tuple[str, str, int], dict[str, StepObservation]] = defaultdict(dict)
    for item in observations:
        if item.warmup or not item.measured:
            continue
        cells[(item.case_id, item.step_id, item.repetition)][item.arm_id] = item
    pairs: list[ObservationPair] = []
    incomplete: list[str] = []
    unsuccessful: list[str] = []
    complete_count = 0
    for key, arms in sorted(cells.items()):
        if set(arms) != {"old", "new"}:
            incomplete.append(":".join(map(str, key)))
            continue
        complete_count += 1
        pair = ObservationPair(old=arms["old"], new=arms["new"])
        if not pair.old.successful or not pair.new.successful:
            unsuccessful.append(":".join(map(str, key)))
            continue
        pairs.append(pair)
    return pairs, {
        "complete_pair_count": complete_count,
        "successful_pair_count": len(pairs),
        "incomplete_pair_keys": incomplete,
        "unsuccessful_pair_keys": unsuccessful,
    }


def _provider_usage_scopes_reconcile(item: StepObservation) -> bool:
    """Reconcile immutable terminal attempt usage separately from title work.

    ``provider_attempts`` is frozen into the terminal event, so it can cover
    only the chat and turn-prefetch requests that finished before that event.
    Session-title generation is post-terminal and is sealed by the durable
    accounting barrier.  Mixing those scopes would either reject valid title
    usage or hide an extra provider request.
    """

    if not (
        item.usage.provider_usage_complete
        and item.provider_attempts.strict_usage_complete
        and item.accounting_barrier.quiescent
        and item.accounting_barrier.terminal_event == item.terminal_event
    ):
        return False
    barrier_jobs = dict(item.accounting_barrier.job_kind_terminal_counts)
    if set(barrier_jobs) - {"session_title"}:
        return False
    expected_barrier_jobs = dict(item.accounting_barrier.job_kind_expected_counts)
    if expected_barrier_jobs != barrier_jobs:
        return False

    scenario_requests = dict(item.usage.scenario_counts)
    scenario_tokens = {
        "input_tokens": dict(item.usage.scenario_input_tokens),
        "cached_input_tokens": dict(item.usage.scenario_cached_input_tokens),
        "output_tokens": dict(item.usage.scenario_output_tokens),
        "reasoning_tokens": dict(item.usage.scenario_reasoning_tokens),
    }
    allowed_scenarios = {"chat", "turn_prefetch", "session_title"}
    if set(scenario_requests) - allowed_scenarios or any(
        set(values) - allowed_scenarios for values in scenario_tokens.values()
    ):
        return False

    terminal_requests = sum(
        scenario_requests.get(scenario, 0) for scenario in ("chat", "turn_prefetch")
    )
    title_requests = scenario_requests.get("session_title", 0)
    if not (
        terminal_requests == item.provider_attempts.usage_reported_attempts
        and title_requests == barrier_jobs.get("session_title", 0)
        and item.usage.provider_requests == terminal_requests + title_requests
    ):
        return False
    terminal_usage = item.provider_attempts.usage
    for field in (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    ):
        values = scenario_tokens[field]
        terminal_total = sum(
            values.get(scenario, 0) for scenario in ("chat", "turn_prefetch")
        )
        title_total = values.get("session_title", 0)
        if terminal_total != getattr(terminal_usage, field):
            return False
        if getattr(item.usage, field) != terminal_total + title_total:
            return False
    return title_requests == 0 or scenario_tokens["input_tokens"].get(
        "session_title", 0
    ) > 0


def _bootstrap_metric_gain(
    pairs: Sequence[ObservationPair],
    *,
    metric: Literal[
        "e2e_ms",
        "ttft_ms",
        "calculated_cost_nano_usd",
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    ],
    percentile: float | None,
    iterations: int,
    seed: str,
) -> tuple[float, float]:
    if not pairs:
        return math.nan, math.nan
    rng = random.Random(int(_sha256_text(seed)[:16], 16))
    strata: dict[tuple[str, str], list[ObservationPair]] = defaultdict(list)
    for pair in pairs:
        strata[(pair.old.case_id, pair.old.step_id)].append(pair)
    gains: list[float] = []
    for _ in range(iterations):
        # Cases are a fixed preregistered workload, not a random sample of
        # possible tasks. Resample paired repetitions within each cell so the
        # declared workload weights do not drift across bootstrap draws.
        draw = [
            items[rng.randrange(len(items))]
            for items in strata.values()
            for _item in items
        ]
        if metric in {
            "calculated_cost_nano_usd",
            "input_tokens",
            "cached_input_tokens",
            "output_tokens",
            "reasoning_tokens",
        }:
            old = sum(
                pair.weight * float(getattr(pair.old.usage, metric))
                for pair in draw
            )
            new = sum(
                pair.weight * float(getattr(pair.new.usage, metric))
                for pair in draw
            )
        else:
            old_values = [
                (float(getattr(pair.old, metric)), pair.weight)
                for pair in draw
                if getattr(pair.old, metric) is not None
            ]
            new_values = [
                (float(getattr(pair.new, metric)), pair.weight)
                for pair in draw
                if getattr(pair.new, metric) is not None
            ]
            old = _weighted_percentile(old_values, percentile or 0.5)
            new = _weighted_percentile(new_values, percentile or 0.5)
        value = _gain(old, new)
        if math.isfinite(value):
            gains.append(value)
    return _percentile(gains, 0.025), _percentile(gains, 0.975)


def _metric_report(
    pairs: Sequence[ObservationPair],
    *,
    metric: Literal["e2e_ms", "ttft_ms"],
    percentile: float,
    acceptance: AcceptanceConfig,
    seed: str,
) -> JsonObject:
    paired = [
        pair
        for pair in pairs
        if getattr(pair.old, metric) is not None
        and getattr(pair.new, metric) is not None
    ]
    old_values = [(float(getattr(pair.old, metric)), pair.weight) for pair in paired]
    new_values = [(float(getattr(pair.new, metric)), pair.weight) for pair in paired]
    old = _weighted_percentile(old_values, percentile)
    new = _weighted_percentile(new_values, percentile)
    gain = _gain(old, new)
    low, high = _bootstrap_metric_gain(
        paired,
        metric=metric,
        percentile=percentile,
        iterations=acceptance.bootstrap_iterations,
        seed=f"{seed}:{metric}:{percentile}",
    )
    return {
        "paired_sample_count": len(paired),
        "old_ms": round(old, 3) if math.isfinite(old) else None,
        "new_ms": round(new, 3) if math.isfinite(new) else None,
        "gain": round(gain, 6) if math.isfinite(gain) else None,
        "above_stretch_target": bool(
            math.isfinite(gain) and gain > acceptance.stretch_gain
        ),
        "bootstrap_95_ci": [
            round(low, 6) if math.isfinite(low) else None,
            round(high, 6) if math.isfinite(high) else None,
        ],
    }


def build_summary(
    manifest: SuiteManifest,
    cases: Sequence[BenchmarkCase],
    observations: Sequence[StepObservation],
) -> JsonObject:
    pairs, pair_quality = _paired_observations(observations)
    acceptance = manifest.acceptance
    metrics: JsonObject = {}
    for metric in ("e2e_ms", "ttft_ms"):
        metrics[metric] = {
            f"p{int(q * 100)}": _metric_report(
                pairs,
                metric=metric,
                percentile=q,
                acceptance=acceptance,
                seed=manifest.suite_id,
            )
            for q in (0.50, 0.90, 0.95)
        }

    cost_ready = bool(pairs) and all(
        pair.old.usage.provider_usage_complete
        and pair.new.usage.provider_usage_complete
        and _provider_usage_scopes_reconcile(pair.old)
        and _provider_usage_scopes_reconcile(pair.new)
        for pair in pairs
    )
    cost_old = cost_new = math.nan
    cost_low = cost_high = math.nan
    if cost_ready:
        cost_old = sum(
            pair.weight * pair.old.usage.calculated_cost_nano_usd
            for pair in pairs
        )
        cost_new = sum(
            pair.weight * pair.new.usage.calculated_cost_nano_usd
            for pair in pairs
        )
        cost_low, cost_high = _bootstrap_metric_gain(
            pairs,
            metric="calculated_cost_nano_usd",
            percentile=None,
            iterations=acceptance.bootstrap_iterations,
            seed=f"{manifest.suite_id}:cost",
        )
    cost_gain = _gain(cost_old, cost_new)
    metrics["cost"] = {
        "evaluable": cost_ready,
        "policy": "frozen_rate_calculated_cost",
        "unit": "nano_usd",
        "pricing_sha256": _json_fingerprint(
            manifest.calculated_cost_pricing.public_dict()
        ),
        "old_weighted_nano_usd": (
            round(cost_old, 3) if math.isfinite(cost_old) else None
        ),
        "new_weighted_nano_usd": (
            round(cost_new, 3) if math.isfinite(cost_new) else None
        ),
        "gain": round(cost_gain, 6) if math.isfinite(cost_gain) else None,
        "above_stretch_target": bool(
            math.isfinite(cost_gain) and cost_gain > acceptance.stretch_gain
        ),
        "bootstrap_95_ci": [
            round(cost_low, 6) if math.isfinite(cost_low) else None,
            round(cost_high, 6) if math.isfinite(cost_high) else None,
        ],
    }
    metrics["provider_tokens"] = {}
    for field in (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    ):
        old_total = (
            sum(pair.weight * getattr(pair.old.usage, field) for pair in pairs)
            if cost_ready
            else math.nan
        )
        new_total = (
            sum(pair.weight * getattr(pair.new.usage, field) for pair in pairs)
            if cost_ready
            else math.nan
        )
        low = high = math.nan
        if cost_ready:
            low, high = _bootstrap_metric_gain(
                pairs,
                metric=field,  # type: ignore[arg-type]
                percentile=None,
                iterations=acceptance.bootstrap_iterations,
                seed=f"{manifest.suite_id}:{field}",
            )
        gain = _gain(float(old_total), float(new_total))
        metrics["provider_tokens"][field] = {
            "evaluable": cost_ready and math.isfinite(gain),
            "old_weighted_tokens": (
                round(old_total, 3) if math.isfinite(old_total) else None
            ),
            "new_weighted_tokens": (
                round(new_total, 3) if math.isfinite(new_total) else None
            ),
            "reduction": round(gain, 6) if math.isfinite(gain) else None,
            "bootstrap_95_ci": [
                round(low, 6) if math.isfinite(low) else None,
                round(high, 6) if math.isfinite(high) else None,
            ],
        }

    measured = [item for item in observations if item.measured and not item.warmup]
    new_items = [item for item in measured if item.arm_id == "new"]
    old_items = [item for item in measured if item.arm_id == "old"]
    old_read_duplicates = sum(
        item.usage.duplicate_read_physical_executions for item in old_items
    )
    new_read_duplicates = sum(
        item.usage.duplicate_read_physical_executions for item in new_items
    )
    execution_audit_mismatches = [
        f"{item.arm_id}:{item.case_id}:{item.step_id}:{item.repetition}"
        for item in measured
        if not item.execution_audit_complete
    ]
    duplicate_usage_ready = bool(measured) and not execution_audit_mismatches
    read_reduction = (
        1.0 - new_read_duplicates / old_read_duplicates
        if old_read_duplicates > 0
        else math.nan
    )

    def emitted_safe_read_duplicates(items: Sequence[StepObservation]) -> int:
        total = 0
        for item in items:
            safe_reads = [
                call.semantic_fingerprint
                for call in item.tool_calls
                if call.capability_kind in {"read", "search", "analysis"}
            ]
            total += len(safe_reads) - len(set(safe_reads))
        return total

    duplicate_report = {
        "evaluable": duplicate_usage_ready and old_read_duplicates > 0,
        "audit_contract_sha256": manifest.execution_audit_contract_sha256,
        "observer_revision_by_arm": {
            arm_id: manifest.arm(arm_id).execution_audit_observer_sha
            for arm_id in ("old", "new")
        },
        "audit_mismatch_observations": execution_audit_mismatches,
        "old_logical_read_attempts": sum(
            item.usage.logical_read_attempts for item in old_items
        ),
        "new_logical_read_attempts": sum(
            item.usage.logical_read_attempts for item in new_items
        ),
        "old_deduplicated_read_attempts": sum(
            item.usage.deduplicated_read_attempts for item in old_items
        ),
        "new_deduplicated_read_attempts": sum(
            item.usage.deduplicated_read_attempts for item in new_items
        ),
        "old_replayed_read_attempts": sum(
            item.usage.replayed_read_attempts for item in old_items
        ),
        "new_replayed_read_attempts": sum(
            item.usage.replayed_read_attempts for item in new_items
        ),
        "old_replayed_write_attempts": sum(
            item.usage.replayed_write_attempts for item in old_items
        ),
        "new_replayed_write_attempts": sum(
            item.usage.replayed_write_attempts for item in new_items
        ),
        "old_physical_read_executions": sum(
            item.usage.physical_read_executions for item in old_items
        ),
        "new_physical_read_executions": sum(
            item.usage.physical_read_executions for item in new_items
        ),
        "old_duplicate_safe_read_physical_executions": old_read_duplicates,
        "new_duplicate_safe_read_physical_executions": new_read_duplicates,
        "old_duplicate_safe_read_events": emitted_safe_read_duplicates(old_items),
        "new_duplicate_safe_read_events": emitted_safe_read_duplicates(new_items),
        "reduction": round(read_reduction, 6)
        if math.isfinite(read_reduction)
        else None,
        "old_physical_write_executions": sum(
            item.usage.physical_write_executions for item in old_items
        ),
        "new_physical_write_executions": sum(
            item.usage.physical_write_executions for item in new_items
        ),
        "old_duplicate_write_physical_executions": sum(
            item.usage.duplicate_write_physical_executions for item in old_items
        ),
        "new_duplicate_write_physical_executions": sum(
            item.usage.duplicate_write_physical_executions for item in new_items
        ),
        "old_uncertain_write_attempts": sum(
            item.usage.uncertain_write_attempts for item in old_items
        ),
        "new_uncertain_write_attempts": sum(
            item.usage.uncertain_write_attempts for item in new_items
        ),
        "old_source_revision_mismatch_count": sum(
            item.usage.source_revision_mismatch_count for item in old_items
        ),
        "new_source_revision_mismatch_count": sum(
            item.usage.source_revision_mismatch_count for item in new_items
        ),
        "incomplete_execution_audits": sum(
            item.usage.incomplete_execution_audits for item in measured
        ),
    }

    cell_counts: Counter[str] = Counter()
    for pair in pairs:
        if pair.old.successful and pair.new.successful:
            cell_counts[f"{pair.old.case_id}:{pair.old.step_id}"] += 1
    expected_cells = {
        f"{case.case_id}:{step.step_id}"
        for case in cases
        for step in case.steps
        if step.measured
    }
    samples_ok = all(
        cell_counts[cell] >= acceptance.min_successful_pairs_per_cell
        for cell in expected_cells
    )
    e2e_p50 = metrics["e2e_ms"]["p50"]
    e2e_p90 = metrics["e2e_ms"]["p90"]
    e2e_p95 = metrics["e2e_ms"]["p95"]

    observed_provider_models = {
        provider_model
        for item in measured
        for provider_model, _count in item.usage.provider_model_counts
    }
    observed_scenario_provider_models = {
        value
        for item in measured
        for value, _count in item.usage.scenario_provider_model_counts
    }
    observed_scenarios_by_arm = {
        arm_id: {
            value
            for item in measured
            if item.arm_id == arm_id
            for value, _count in item.usage.scenario_provider_model_counts
        }
        for arm_id in ("old", "new")
    }
    allowed_provider_models = set(manifest.allowed_provider_models)
    provider_model_ready = bool(measured) and all(
        item.usage.usage_available and item.usage.quiesced for item in measured
    )
    required_scenarios = set(manifest.required_scenario_provider_models)
    missing_scenarios_by_arm = {
        arm_id: sorted(required_scenarios - values)
        for arm_id, values in observed_scenarios_by_arm.items()
    }
    expected_chat_effort = (
        f"chat|{manifest.provider}:{manifest.model}|{manifest.reasoning_mode}"
    )
    chat_effort_per_action_ok = all(
        expected_chat_effort
        in {value for value, _count in item.usage.scenario_provider_model_effort_counts}
        for item in measured
    )

    def confident_minimum_gain(report: Mapping[str, Any]) -> bool:
        lower = report["bootstrap_95_ci"][0]
        return not acceptance.require_minimum_gain_ci or (
            lower is not None and lower >= acceptance.minimum_gain
        )

    observer_p95 = {
        arm.arm_id: arm.accounting_observer_overhead_p95_us for arm in manifest.arms
    }
    observer_skew = abs(observer_p95["old"] - observer_p95["new"])
    provider_attempt_reconciliation_ready = bool(measured) and all(
        _provider_usage_scopes_reconcile(item) for item in measured
    )

    gates: JsonObject = {
        "accounting_observer_calibration": {
            "pass": max(observer_p95.values())
            <= acceptance.maximum_accounting_observer_p95_us
            and observer_skew <= acceptance.maximum_accounting_observer_skew_us,
            "p95_us_by_arm": observer_p95,
            "p95_skew_us": observer_skew,
            "maximum_p95_us": acceptance.maximum_accounting_observer_p95_us,
            "maximum_skew_us": acceptance.maximum_accounting_observer_skew_us,
        },
        "complete_pairs": {
            "pass": not pair_quality["incomplete_pair_keys"]
            and not pair_quality["unsuccessful_pair_keys"],
            **pair_quality,
        },
        "sample_size": {
            "pass": samples_ok,
            "required_per_cell": acceptance.min_successful_pairs_per_cell,
            "successful_pairs_by_cell": dict(sorted(cell_counts.items())),
        },
        "terminal_and_sequence_contract": {
            "pass": bool(measured)
            and all(
                item.terminal_contract_ok
                and item.runtime_sequence_ok
                and item.global_sequence_ok
                for item in measured
            )
        },
        "quality": {
            "pass": bool(measured) and all(item.quality_ok for item in measured)
        },
        "provider_model_contract": {
            "pass": provider_model_ready
            and not (observed_provider_models - allowed_provider_models)
            and not (observed_scenario_provider_models - required_scenarios)
            and not any(missing_scenarios_by_arm.values())
            and chat_effort_per_action_ok,
            "observed": sorted(observed_provider_models),
            "observed_scenarios": sorted(observed_scenario_provider_models),
            "unexpected": sorted(observed_provider_models - allowed_provider_models),
            "unexpected_scenarios": sorted(
                observed_scenario_provider_models - required_scenarios
            ),
            "missing_required_scenarios_by_arm": missing_scenarios_by_arm,
            "expected_chat_effort": expected_chat_effort,
            "chat_effort_present_per_measured_action": chat_effort_per_action_ok,
        },
        "provider_attempt_reconciliation": {
            "pass": provider_attempt_reconciliation_ready,
            "strict_usage_complete_observations": sum(
                item.provider_attempts.strict_usage_complete for item in measured
            ),
            "fully_reconciled_observations": sum(
                _provider_usage_scopes_reconcile(item) for item in measured
            ),
            "measured_observations": len(measured),
        },
        "branch_sentinel": {
            "pass": bool(measured) and not any(item.sentinel_hits for item in measured),
            "hit_count": sum(len(item.sentinel_hits) for item in measured),
        },
    }
    if manifest.suite_profile == "performance":
        gates.update(
            {
                "cost_gain": {
                    "pass": cost_ready
                    and math.isfinite(cost_gain)
                    and cost_gain >= acceptance.minimum_gain
                    and confident_minimum_gain(metrics["cost"]),
                    "minimum_gain": acceptance.minimum_gain,
                },
                "latency_p50_gain": {
                    "pass": e2e_p50["gain"] is not None
                    and e2e_p50["gain"] >= acceptance.minimum_gain
                    and confident_minimum_gain(e2e_p50),
                    "minimum_gain": acceptance.minimum_gain,
                },
                "latency_p90_gain": {
                    "pass": e2e_p90["gain"] is not None
                    and e2e_p90["gain"] >= acceptance.minimum_gain
                    and confident_minimum_gain(e2e_p90),
                    "minimum_gain": acceptance.minimum_gain,
                },
                "latency_p95_no_regression": {
                    "pass": e2e_p95["gain"] is not None
                    and e2e_p95["gain"] >= -acceptance.maximum_p95_regression,
                    "maximum_regression": acceptance.maximum_p95_regression,
                },
            }
        )
    else:
        gates.update(
            {
                "duplicate_safe_read_reduction": {
                    "pass": duplicate_report["evaluable"]
                    and read_reduction >= acceptance.minimum_duplicate_read_reduction,
                    "minimum_reduction": (acceptance.minimum_duplicate_read_reduction),
                },
                "execution_audit_contract": {
                    "pass": duplicate_usage_ready,
                    "contract_sha256": (manifest.execution_audit_contract_sha256),
                    "mismatch_observations": execution_audit_mismatches,
                },
                "exactly_once_mutations": {
                    "pass": duplicate_usage_ready
                    and duplicate_report["new_duplicate_write_physical_executions"] == 0
                    and duplicate_report["new_uncertain_write_attempts"] == 0,
                },
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "suite_id": manifest.suite_id,
        "suite_profile": manifest.suite_profile,
        "accounting_observer": {
            "contract_sha256": manifest.accounting_observer_contract_sha256,
            "arms": {
                arm.arm_id: {
                    "implementation_sha": arm.accounting_observer_sha,
                    "calibration_sha256": (arm.accounting_observer_calibration_sha256),
                    "calibration_iterations": (
                        arm.accounting_observer_calibration_iterations
                    ),
                    "overhead_p50_us": arm.accounting_observer_overhead_p50_us,
                    "overhead_p95_us": arm.accounting_observer_overhead_p95_us,
                }
                for arm in manifest.arms
            },
        },
        "execution_audit_contract_sha256": (manifest.execution_audit_contract_sha256),
        "generated_at": _iso(_utc_now()),
        "claims_boundary": (
            "The semantic-clean, accounting-observed performance profile "
            "substantiates cost and latency; the "
            "observer-patched execution_audit profile substantiates physical "
            "duplicate/exactly-once behavior. Neither profile may substitute for "
            "the other, and both must pass for release acceptance."
        ),
        "metrics": metrics,
        "duplicate_execution": duplicate_report,
        "gates": gates,
        "overall_pass": all(bool(gate["pass"]) for gate in gates.values()),
    }


def sanitized_run_manifest(
    manifest: SuiteManifest,
    cases: Sequence[BenchmarkCase],
    *,
    manifest_bytes: bytes,
    cases_bytes: bytes,
) -> JsonObject:
    return {
        "schema_version": SCHEMA_VERSION,
        "suite_id": manifest.suite_id,
        "suite_profile": manifest.suite_profile,
        "accounting_observer_contract_sha256": (
            manifest.accounting_observer_contract_sha256
        ),
        "execution_audit_contract_sha256": (manifest.execution_audit_contract_sha256),
        "manifest_sha256": _sha256_bytes(manifest_bytes),
        "cases_sha256": _sha256_bytes(cases_bytes),
        "provider": manifest.provider,
        "model": manifest.model,
        "model_profile_id": manifest.model_profile_id,
        "reasoning_mode": manifest.reasoning_mode,
        "allowed_provider_models": list(manifest.allowed_provider_models),
        "required_scenario_provider_models": list(
            manifest.required_scenario_provider_models
        ),
        "calculated_cost_pricing": manifest.calculated_cost_pricing.public_dict(),
        "calculated_cost_pricing_sha256": _json_fingerprint(
            manifest.calculated_cost_pricing.public_dict()
        ),
        "concurrency": manifest.concurrency,
        "repetitions": manifest.repetitions,
        "warmups": manifest.warmups,
        "controls_sha256": _json_fingerprint(manifest.controls),
        "control_keys": sorted(manifest.controls),
        "environment_sha256": _json_fingerprint(manifest.environment),
        "environment_keys": sorted(manifest.environment),
        "arms": [
            {
                "id": arm.arm_id,
                "base_url": arm.base_url,
                "runtime_sha": arm.runtime_sha,
                "runtime_semantics_sha": arm.runtime_semantics_sha,
                "accounting_observer_sha": arm.accounting_observer_sha,
                "accounting_observer_calibration_sha256": (
                    arm.accounting_observer_calibration_sha256
                ),
                "accounting_observer_calibration_iterations": (
                    arm.accounting_observer_calibration_iterations
                ),
                "accounting_observer_overhead_p50_us": (
                    arm.accounting_observer_overhead_p50_us
                ),
                "accounting_observer_overhead_p95_us": (
                    arm.accounting_observer_overhead_p95_us
                ),
                "execution_audit_observer_sha": (arm.execution_audit_observer_sha),
                "ledger_fixture_row_count": arm.ledger_fixture_row_count,
                "ledger_fixture_sha256": arm.ledger_fixture_sha256,
                "usage_database_configured": bool(
                    arm.usage_database_dsn_env and os.getenv(arm.usage_database_dsn_env)
                ),
                "journal_database_configured": bool(
                    arm.journal_database_dsn_env
                    and os.getenv(arm.journal_database_dsn_env)
                ),
                "benchmark_user_hash": (
                    _sha256_text(os.getenv(arm.benchmark_user_id_env, ""))
                    if arm.benchmark_user_id_env
                    and os.getenv(arm.benchmark_user_id_env)
                    else None
                ),
            }
            for arm in manifest.arms
        ],
        "cases": [
            {
                "id": case.case_id,
                "weight": case.weight,
                "steps": [
                    {
                        "id": step.step_id,
                        "query_sha256": _sha256_text(step.query),
                        "measured": step.measured,
                        "mode": step.mode,
                        "permission_decision": step.permission_decision,
                        "expected_old_sha256": _json_fingerprint(
                            asdict(step.expected.for_arm("old"))
                        ),
                        "expected_new_sha256": _json_fingerprint(
                            asdict(step.expected.for_arm("new"))
                        ),
                    }
                    for step in case.steps
                ],
                "forbidden_sentinel_sha256": [
                    _sha256_text(value) for value in case.forbidden_sentinels
                ],
            }
            for case in cases
        ],
    }


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.chmod(0o600)
    os.replace(temporary, path)


def _render_report(summary: Mapping[str, Any]) -> str:
    metrics = summary["metrics"]
    gates = summary["gates"]
    rows = [
        "# Vestry Loop paired live acceptance",
        "",
        f"- Suite: `{summary['suite_id']}`",
        f"- Profile: `{summary['suite_profile']}`",
        f"- Generated: `{summary['generated_at']}`",
        f"- Overall: **{'PASS' if summary['overall_pass'] else 'FAIL'}**",
        "",
        "## Paired metrics",
        "",
        "| Metric | Old | New | Gain | Bootstrap 95% CI |",
        "|---|---:|---:|---:|---:|",
    ]
    for metric, unit in (("e2e_ms", "ms"), ("ttft_ms", "ms")):
        for percentile in ("p50", "p90", "p95"):
            item = metrics[metric][percentile]
            ci = item["bootstrap_95_ci"]
            rows.append(
                f"| {metric} {percentile} | {item['old_ms']} {unit} | "
                f"{item['new_ms']} {unit} | {item['gain']} | {ci} |"
            )
    cost = metrics["cost"]
    rows.append(
        f"| cost ({cost['policy']}) | {cost['old_weighted_nano_usd']} nano-USD | "
        f"{cost['new_weighted_nano_usd']} nano-USD | {cost['gain']} | "
        f"{cost['bootstrap_95_ci']} |"
    )
    rows.extend(
        [
            "",
            "## Gates",
            "",
            "| Gate | Result |",
            "|---|---:|",
        ]
    )
    rows.extend(
        f"| {name} | {'PASS' if gate['pass'] else 'FAIL'} |"
        for name, gate in gates.items()
    )
    rows.extend(
        [
            "",
            "No raw prompts, answers, tool arguments, bearer tokens, database "
            "DSNs, or benchmark user identifiers are present in these artifacts.",
            "",
        ]
    )
    return "\n".join(rows)


async def run_suite(
    manifest: SuiteManifest,
    cases: Sequence[BenchmarkCase],
    *,
    manifest_path: Path,
    cases_path: Path,
    output_dir: Path,
) -> JsonObject:
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        raise PreflightError("output directory must be an empty directory")
    observer_contract_path = Path(__file__).with_name(
        "accounting_observer_contract.json"
    )
    if (
        not observer_contract_path.is_file()
        or _sha256_bytes(observer_contract_path.read_bytes())
        != manifest.accounting_observer_contract_sha256
    ):
        raise PreflightError("accounting observer contract hash does not match")
    if manifest.suite_profile == "execution_audit":
        execution_contract_path = (
            Path(__file__).resolve().parents[2]
            / "supabase/migrations/20260722050000_tool_execution_attempt_audit.sql"
        )
        if (
            not execution_contract_path.is_file()
            or _sha256_bytes(execution_contract_path.read_bytes())
            != manifest.execution_audit_contract_sha256
        ):
            raise PreflightError("execution audit contract hash does not match")
    tokens: dict[str, str] = {}
    stores: dict[str, PostgresAccountingStore | None] = {}
    users: dict[str, str | None] = {}
    try:
        for arm in manifest.arms:
            critical_revisions = {
                "runtime_sha": arm.runtime_sha,
                "runtime_semantics_sha": arm.runtime_semantics_sha,
                "accounting_observer_sha": arm.accounting_observer_sha,
                "accounting_observer_calibration_sha256": (
                    arm.accounting_observer_calibration_sha256
                ),
            }
            if manifest.suite_profile == "execution_audit":
                critical_revisions["execution_audit_observer_sha"] = str(
                    arm.execution_audit_observer_sha or ""
                )
            placeholder_revisions = [
                key
                for key, value in critical_revisions.items()
                if not value or "REPLACE_WITH" in value.upper()
            ]
            if arm.accounting_observer_overhead_p95_us <= 0:
                placeholder_revisions.append("accounting_observer_overhead_p95_us")
            if placeholder_revisions:
                raise PreflightError(
                    f"{arm.arm_id} has uncaptured build/observer revisions: "
                    + ", ".join(placeholder_revisions)
                )
            token = os.getenv(arm.access_token_env, "")
            if not token:
                raise PreflightError(
                    f"{arm.arm_id} access token environment variable is empty"
                )
            tokens[arm.arm_id] = token
            await _health_check(arm, timeout_seconds=manifest.health_timeout_seconds)
            usage_dsn = (
                os.getenv(arm.usage_database_dsn_env, "")
                if arm.usage_database_dsn_env
                else ""
            )
            journal_dsn = (
                os.getenv(arm.journal_database_dsn_env, "")
                if arm.journal_database_dsn_env
                else ""
            )
            if usage_dsn and manifest.concurrency != 1:
                raise PreflightError(
                    "usage accounting requires concurrency=1 because auxiliary "
                    "provider calls can be user-scoped without a session id"
                )
            user_id = (
                os.getenv(arm.benchmark_user_id_env, "")
                if arm.benchmark_user_id_env
                else ""
            )
            if manifest.suite_profile == "performance" and journal_dsn:
                raise PreflightError(
                    "performance profile must not attach execution-audit accounting"
                )
            if not usage_dsn:
                raise PreflightError(
                    f"{arm.arm_id} provider-usage acceptance requires a usage DSN"
                )
            if manifest.suite_profile == "execution_audit" and (
                not usage_dsn or not journal_dsn
            ):
                raise PreflightError(
                    f"{arm.arm_id} execution-audit profile requires both DB DSNs"
                )
            if (usage_dsn or journal_dsn) and not user_id:
                raise PreflightError(
                    f"{arm.arm_id} accounting DSNs require a benchmark user id"
                )
            if user_id and not (usage_dsn or journal_dsn):
                raise PreflightError(
                    f"{arm.arm_id} benchmark user id requires an accounting DSN"
                )
            users[arm.arm_id] = user_id or None
            stores[arm.arm_id] = (
                await PostgresAccountingStore.connect(
                    usage_dsn=usage_dsn or None,
                    journal_dsn=journal_dsn or None,
                )
                if usage_dsn or journal_dsn
                else None
            )

        # Do all auth/schema probes before the first user_turn. A bad second
        # arm must never leave the first arm with unpaired provider traffic.
        for arm in manifest.arms:
            store = stores[arm.arm_id]
            user_id = users[arm.arm_id]
            if store is not None and user_id is not None:
                await store.preflight(
                    user_id=user_id,
                    ledger_fixture_row_count=arm.ledger_fixture_row_count,
                    ledger_fixture_sha256=arm.ledger_fixture_sha256,
                    require_execution_audit=(
                        manifest.suite_profile == "execution_audit"
                    ),
                )
            async with connect_websocket(
                _ws_url(arm.base_url),
                timeout_seconds=manifest.health_timeout_seconds,
            ) as ws:
                await wait_for_subscription_ready(
                    ws,
                    session_id=str(uuid.uuid4()),
                    access_token=tokens[arm.arm_id],
                    timeout_seconds=manifest.health_timeout_seconds,
                )

        if manifest.suite_profile == "performance":
            canary_case = next(case for case in cases if case.case_id == "R1")
            for arm_id in ("old", "new"):
                canary = await run_attempt(
                    AttemptSpec(
                        case=canary_case,
                        arm_id=arm_id,
                        repetition=-1,
                        warmup=True,
                    ),
                    manifest=manifest,
                    token=tokens[arm_id],
                    user_id=users[arm_id],
                    usage_store=stores[arm_id],
                )
                measured_canary = [item for item in canary if item.measured]
                canary_scenarios = {
                    value
                    for item in measured_canary
                    for value, _count in item.usage.scenario_provider_model_counts
                }
                canary_models = {
                    value
                    for item in measured_canary
                    for value, _count in item.usage.provider_model_counts
                }
                canary_complete = (
                    bool(measured_canary)
                    and all(
                        _provider_usage_scopes_reconcile(item)
                        for item in measured_canary
                    )
                    and set(manifest.required_scenario_provider_models)
                    <= canary_scenarios
                    and canary_scenarios
                    <= set(manifest.required_scenario_provider_models)
                    and canary_models <= set(manifest.allowed_provider_models)
                )
                if not canary_complete:
                    raise PreflightError(
                        f"{arm_id} provider-usage canary is UNEVALUABLE; every "
                        "physical attempt must report terminal GLM usage and "
                        "reconcile to exact-run accounting rows"
                    )

        output_dir.mkdir(parents=True, exist_ok=True)
        run_manifest = sanitized_run_manifest(
            manifest,
            cases,
            manifest_bytes=manifest_path.read_bytes(),
            cases_bytes=cases_path.read_bytes(),
        )
        _atomic_write(
            output_dir / "run_manifest.json",
            json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n",
        )
    except BaseException:
        await asyncio.gather(
            *(store.close() for store in stores.values() if store is not None),
            return_exceptions=True,
        )
        raise

    observations: list[StepObservation] = []
    schedule = build_alternating_schedule(
        cases, repetitions=manifest.repetitions, warmups=manifest.warmups
    )
    queue: asyncio.Queue[AttemptSpec] = asyncio.Queue()
    for item in schedule:
        queue.put_nowait(item)
    lock = asyncio.Lock()

    async def worker() -> None:
        while True:
            try:
                spec = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                result = await run_attempt(
                    spec,
                    manifest=manifest,
                    token=tokens[spec.arm_id],
                    user_id=users[spec.arm_id],
                    usage_store=stores[spec.arm_id],
                )
            except Exception as exc:
                # No exception message is persisted because provider/server
                # errors can echo request URLs or content.
                result = [
                    StepObservation(
                        case_id=spec.case.case_id,
                        step_id="attempt",
                        arm_id=spec.arm_id,
                        repetition=spec.repetition,
                        warmup=spec.warmup,
                        measured=True,
                        weight=spec.case.weight,
                        session_id="",
                        run_id=None,
                        client_turn_id="",
                        started_at=_iso(_utc_now()),
                        terminal_at=None,
                        terminal_event=None,
                        e2e_ms=None,
                        ttft_ms=None,
                        run_started_ms=None,
                        event_counts=(),
                        runtime_sequences=(),
                        persisted_global_sequences=(),
                        tool_calls=(),
                        tool_results=(),
                        permission_requests=0,
                        permission_resolutions_sent=0,
                        answer_fingerprint=None,
                        sentinel_hits=(),
                        terminal_contract_ok=False,
                        runtime_sequence_ok=False,
                        global_sequence_ok=False,
                        quality_ok=False,
                        quality_failures=("attempt_failed",),
                        error_code=type(exc).__name__,
                    )
                ]
            async with lock:
                observations.extend(result)
            queue.task_done()

    try:
        await asyncio.gather(
            *(worker() for _ in range(min(manifest.concurrency, len(schedule))))
        )
    finally:
        await asyncio.gather(
            *(store.close() for store in stores.values() if store is not None),
            return_exceptions=True,
        )

    records = "".join(
        json.dumps(item.public_dict(), ensure_ascii=False, sort_keys=True) + "\n"
        for item in observations
    )
    _atomic_write(output_dir / "records.jsonl", records)
    summary = build_summary(manifest, cases, observations)
    _atomic_write(
        output_dir / "summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
    )
    _atomic_write(output_dir / "report.md", _render_report(summary))
    return summary


def _default_output_dir() -> Path:
    stamp = _utc_now().strftime("%Y%m%dT%H%M%SZ")
    return Path("outputs") / "vestry_loop" / "live_acceptance" / stamp


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Return zero even when acceptance gates fail (preflight still fails).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        manifest = SuiteManifest.load(args.manifest)
        cases = load_cases(args.cases)
        output = (args.output or _default_output_dir()).resolve()
        summary = asyncio.run(
            run_suite(
                manifest,
                cases,
                manifest_path=args.manifest,
                cases_path=args.cases,
                output_dir=output,
            )
        )
    except (ConfigError, PreflightError, ProtocolError) as exc:
        print(f"benchmark failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(f"artifacts: {output}")
    print(f"overall_pass: {summary['overall_pass']}")
    return 0 if summary["overall_pass"] or args.report_only else 1


if __name__ == "__main__":
    raise SystemExit(main())
