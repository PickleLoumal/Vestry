"""Fail-closed access to the Electron owner's local telemetry preferences."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_RUNTIME_MODE_ENV = "VESTRY_RUNTIME_MODE"
_LOCAL_APP_RUNTIME_MODE = "local_app"
_PREFERENCES_FILE_ENV = "VESTRY_TELEMETRY_PREFERENCES_FILE"
_MAX_PREFERENCES_BYTES = 4_096


@dataclass(frozen=True, slots=True)
class TelemetryConsent:
    product_analytics: bool = False
    crash_reports: bool = False


def read_local_telemetry_consent() -> TelemetryConsent:
    """Read the main-process-owned consent file, defaulting safely to disabled."""

    if os.environ.get(_RUNTIME_MODE_ENV) != _LOCAL_APP_RUNTIME_MODE:
        return TelemetryConsent()
    raw_path = os.environ.get(_PREFERENCES_FILE_ENV, "").strip()
    if not raw_path:
        return TelemetryConsent()
    path = Path(raw_path)
    if not path.is_absolute():
        return TelemetryConsent()
    try:
        if path.stat().st_size > _MAX_PREFERENCES_BYTES:
            return TelemetryConsent()
        value: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return TelemetryConsent()
    if not isinstance(value, dict) or value.get("consentGranted") is not True:
        return TelemetryConsent()
    return TelemetryConsent(
        product_analytics=value.get("productAnalytics") is True,
        crash_reports=value.get("crashReports") is True,
    )


def product_analytics_enabled() -> bool:
    return read_local_telemetry_consent().product_analytics


def crash_reports_enabled() -> bool:
    return read_local_telemetry_consent().crash_reports
