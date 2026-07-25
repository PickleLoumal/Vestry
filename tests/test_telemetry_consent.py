from __future__ import annotations

import json
from pathlib import Path

import pytest

from vestry.infrastructure.telemetry_consent import (
    TelemetryConsent,
    read_local_telemetry_consent,
)


def _write_preferences(path: Path, **overrides: bool) -> None:
    value = {
        "consentGranted": False,
        "productAnalytics": False,
        "crashReports": False,
        **overrides,
    }
    path.write_text(json.dumps(value), encoding="utf-8")


def test_local_consent_requires_local_app_runtime_and_absolute_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preferences = tmp_path / "telemetry-preferences.json"
    _write_preferences(
        preferences,
        consentGranted=True,
        productAnalytics=True,
        crashReports=True,
    )
    monkeypatch.delenv("VESTRY_RUNTIME_MODE", raising=False)
    monkeypatch.setenv("VESTRY_TELEMETRY_PREFERENCES_FILE", str(preferences))

    assert read_local_telemetry_consent() == TelemetryConsent()

    monkeypatch.setenv("VESTRY_RUNTIME_MODE", "local_app")
    monkeypatch.setenv("VESTRY_TELEMETRY_PREFERENCES_FILE", "relative.json")

    assert read_local_telemetry_consent() == TelemetryConsent()


def test_local_consent_preserves_independent_purposes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preferences = tmp_path / "telemetry-preferences.json"
    _write_preferences(
        preferences,
        consentGranted=True,
        productAnalytics=True,
        crashReports=False,
    )
    monkeypatch.setenv("VESTRY_RUNTIME_MODE", "local_app")
    monkeypatch.setenv("VESTRY_TELEMETRY_PREFERENCES_FILE", str(preferences))

    assert read_local_telemetry_consent() == TelemetryConsent(
        product_analytics=True,
        crash_reports=False,
    )

    _write_preferences(
        preferences,
        consentGranted=True,
        productAnalytics=False,
        crashReports=True,
    )

    assert read_local_telemetry_consent() == TelemetryConsent(
        product_analytics=False,
        crash_reports=True,
    )


@pytest.mark.parametrize(
    "contents",
    [
        "{",
        json.dumps({"consentGranted": False, "productAnalytics": True}),
        json.dumps(["not", "a", "mapping"]),
        "x" * 4_097,
    ],
)
def test_local_consent_fails_closed_for_invalid_or_ungranted_preferences(
    contents: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preferences = tmp_path / "telemetry-preferences.json"
    preferences.write_text(contents, encoding="utf-8")
    monkeypatch.setenv("VESTRY_RUNTIME_MODE", "local_app")
    monkeypatch.setenv("VESTRY_TELEMETRY_PREFERENCES_FILE", str(preferences))

    assert read_local_telemetry_consent() == TelemetryConsent()
