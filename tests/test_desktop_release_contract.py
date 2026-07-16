"""Static contract for signed desktop packaging and private source maps."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_main_sourcemaps_are_uploaded_after_the_final_build_before_packaging() -> None:
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))
    command = package["scripts"]["dist:sentry"]

    assert command.index("npm run build") < command.index("npm run sentry:sourcemaps")
    assert command.index("npm run sentry:sourcemaps") < command.index(
        "electron-builder"
    )
    assert "npm run dist" not in command


def test_packaged_artifacts_exclude_maps_and_enable_apple_release_security() -> None:
    builder = (ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8")
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )

    assert '"!dist/**/*.map"' in builder
    assert "--exclude '*.map'" in prepare
    assert "identity: null" not in builder
    assert "notarize: true" in builder


def test_beta_workflow_uses_sentry_aware_signed_packaging() -> None:
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")
    secret_preflight = workflow.split("- name: Validate release secrets", 1)[1].split(
        "- name: Install JavaScript dependencies", 1
    )[0]

    assert "npm run dist:sentry" in workflow
    assert "SENTRY_RENDERER_PROJECT" in workflow
    assert "SENTRY_DESKTOP_PROJECT" in workflow
    assert "CSC_LINK" in workflow
    assert "APPLE_API_KEY" in workflow
    assert 'test "$(uname -m)" = "arm64"' in workflow
    for renderer_secret in (
        "VITE_SUPABASE_URL",
        "VITE_SUPABASE_PUBLISHABLE_KEY",
        "VITE_POSTHOG_KEY",
        "VITE_SENTRY_DSN",
    ):
        assert renderer_secret in secret_preflight
    assert "Desktop app config does not match renderer Supabase URL" in workflow
    assert ".ingest.de.sentry.io" in workflow
    assert "Sentry DSNs must share one DE ingestion host" in workflow
    assert "find desktop/release" in workflow
    assert "-name '*.map'" in workflow


def test_desktop_sentry_disables_unscrubbable_native_payloads() -> None:
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")

    assert "Sentry.makeElectronTransport" in main
    assert "hint.attachments = []" in main
    assert "sendClientReports: false" in main
    assert "profilesSampleRate: 0" in main
    assert "enableLogs: false" in main
    for integration in (
        "SentryMinidump",
        "LocalVariables",
        "ContextLines",
        "Screenshots",
        "MainProcessSession",
        "PreloadInjection",
        "RendererEventLoopBlock",
    ):
        assert integration in main


def test_desktop_license_accepts_modern_supabase_publishable_keys() -> None:
    license_source = (ROOT / "desktop/src/license.ts").read_text(encoding="utf-8")

    assert "config.supabasePublishableKey ?? config.supabaseAnonKey" in license_source
