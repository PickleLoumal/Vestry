"""Static contract for signed desktop packaging and private source maps."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from vestry.attribution.contracts import (
    CanonicalLiteral,
    CanonicalQuantity,
    EvidenceItem,
    LiteralSemanticKey,
    QuantityPresentationTransform,
    QuantitySemanticKey,
)

ROOT = Path(__file__).resolve().parents[1]


def test_published_upgrade_is_a_blocking_gate_before_feed_publication() -> None:
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/desktop-beta.yml").read_text())
    steps = next(
        job["steps"]
        for job in workflow["jobs"].values()
        if any(
            "Publish GitHub release" in step.get("name", "")
            for step in job.get("steps", [])
        )
    )
    names = [step.get("name", "") for step in steps]
    index = names.index("Verify previous published app upgrades to this candidate")
    gate = steps[index]
    prepare = names.index("Prepare and verify published upgrade baseline")
    assert prepare < names.index("Build and sign macOS application") < index
    assert not steps[prepare].get("continue-on-error")
    assert names.index("Package notarized DMG and ZIP") < index
    assert index < names.index("Publish GitHub release and updater feed")
    assert not gate.get("continue-on-error")
    assert "if" not in gate
    assert "verify-published-upgrade.mjs" in gate["run"]
    assert '"$RELEASE_VERSION"' in gate["run"]
    assert "SMOKE_PASSWORD" in gate["env"]


def test_attribution_evidence_openapi_matches_backend_wire_contract() -> None:
    openapi = json.loads(
        (ROOT / "frontend/src/shared/api/openapi.json").read_text(encoding="utf-8")
    )
    evidence_models = (
        CanonicalLiteral,
        CanonicalQuantity,
        EvidenceItem,
        LiteralSemanticKey,
        QuantityPresentationTransform,
        QuantitySemanticKey,
    )

    for model in evidence_models:
        backend_properties = model.model_json_schema(by_alias=True)["properties"]
        openapi_properties = openapi["components"]["schemas"][model.__name__][
            "properties"
        ]
        assert set(openapi_properties) == set(backend_properties), model.__name__


def test_runtime_bytecode_pruner_removes_generated_files_and_cache_dirs(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "python"
    cache = runtime / "lib" / "python3.12" / "site-packages" / "demo" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "module.cpython-312.pyc").write_bytes(b"generated")
    (cache / "module.pyo").write_bytes(b"generated")

    subprocess.run(
        [
            "bash",
            str(ROOT / "desktop/scripts/prune-runtime-bytecode.sh"),
            str(runtime),
        ],
        check=True,
    )

    assert not list(runtime.rglob("*.pyc"))
    assert not list(runtime.rglob("*.pyo"))
    assert not list(runtime.rglob("__pycache__"))


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS resource assembly")
def test_cached_runtime_assembly_removes_bytecode_without_rebuilding(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    scripts = repo / "desktop/scripts"
    scripts.mkdir(parents=True)
    for name in (
        "prepare-resources.sh",
        "prune-runtime-bytecode.sh",
        "audit-product-resources.mjs",
    ):
        shutil.copy2(ROOT / "desktop/scripts" / name, scripts / name)
    # This regression exercises Python cache pruning, not resource compilation.
    # The production assembler invokes separate composer and native UI builders.
    (scripts / "prepare-genui-resources.sh").write_text("#!/bin/bash\nexit 0\n")
    (scripts / "prepare-sparkle.sh").write_text("#!/bin/bash\nexit 0\n")
    (scripts / "prepare-messages-access.sh").write_text("#!/bin/bash\nexit 0\n")
    for directory in ("vestry", "alembic", "supabase/migrations"):
        (repo / directory).mkdir(parents=True)
    (repo / "alembic.ini").write_text("[alembic]\n")
    for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        (repo / notice).write_text("test distribution notice\n")
    runtime = repo / "desktop/resources/python"
    (runtime / "bin").mkdir(parents=True)
    (runtime / "bin/python3").symlink_to(sys.executable)
    (scripts / "compile-ledger-bootstrap.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "Path(sys.argv[1], 'ledger-bootstrap.sql').write_text('SELECT 1;')\n"
    )
    package = runtime / "lib/python3.12/site-packages/demo"
    cache = package / "__pycache__"
    cache.mkdir(parents=True)
    source = package / "module.py"
    source.write_text("VALUE = 1\n")
    (cache / "module.cpython-312.pyc").write_bytes(b"local validation")
    (package / "legacy.pyo").write_bytes(b"local validation")

    subprocess.run(
        [
            "bash",
            str(scripts / "prepare-resources.sh"),
            "--skip-python",
            "--skip-frontend",
        ],
        check=True,
    )

    assert (
        repo / "desktop/resources/backend/ledger-bootstrap.sql"
    ).read_text() == "SELECT 1;"
    assert source.read_text() == "VALUE = 1\n"
    assert not list(runtime.rglob("*.pyc"))
    assert not list(runtime.rglob("*.pyo"))
    assert not list(runtime.rglob("__pycache__"))
    assert (repo / "desktop/resources/backend/alembic.ini").is_file()


def test_checked_in_release_version_is_unified() -> None:
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "desktop/package-lock.json").read_text(encoding="utf-8"))
    release_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    uv_lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    python_version = (ROOT / "vestry/_version.py").read_text(encoding="utf-8")

    assert release_version != "0.1.0"
    assert package["version"] == release_version
    assert lock["version"] == release_version
    assert lock["packages"][""]["version"] == release_version
    assert f'version = "{release_version}"' in pyproject
    assert f'[[package]]\nname = "vestry"\nversion = "{release_version}"' in uv_lock
    assert f'__version__ = "{release_version}"' in python_version


def test_desktop_release_dependencies_are_exact_and_supported() -> None:
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))

    assert package["devDependencies"]["electron"] == "43.2.0"
    assert package["devDependencies"]["electron-builder"] == "26.15.3"
    assert package["devDependencies"]["electron-updater"] == "6.8.9"


def test_frontend_release_dependencies_use_the_patched_router_line() -> None:
    package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))

    assert package["dependencies"]["react"] == "19.2.7"
    assert package["dependencies"]["react-dom"] == "19.2.7"
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text(encoding="utf-8"))
    router = package["dependencies"]["react-router"]
    assert router == lock["packages"]["node_modules/react-router"]["version"]
    major, minor, patch = map(int, router.split("."))
    assert major == 8 and (minor, patch) >= (5, 1)
    assert "react-router-dom" not in package["dependencies"]


def test_main_sourcemaps_are_uploaded_after_the_final_build_before_packaging() -> None:
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))
    command = package["scripts"]["dist:sentry"]

    assert command.index("npm run build") < command.index("npm run sentry:sourcemaps")
    assert command.index("npm run sentry:sourcemaps") < command.index(
        "electron-builder"
    )
    assert "npm run dist" not in command


def test_all_desktop_packaging_uses_precise_bounded_macho_discovery() -> None:
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))
    wrapper = (ROOT / "desktop/scripts/run-electron-builder.sh").read_text(
        encoding="utf-8"
    )
    builder = (ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8")
    signer = (ROOT / "desktop/scripts/sign-macos.cjs").read_text(encoding="utf-8")
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )
    bytecode_pruner = (ROOT / "desktop/scripts/prune-runtime-bytecode.sh").read_text(
        encoding="utf-8"
    )

    assert package["scripts"]["electron-builder"] == (
        "bash scripts/run-electron-builder.sh"
    )
    for script in ("pack", "pack:sentry", "dist", "dist:sentry"):
        assert "npm run electron-builder" in package["scripts"][script]
    assert 'REQUESTED_LIMIT="${VESTRY_ELECTRON_BUILDER_NOFILE_LIMIT:-65536}"' in wrapper
    assert 'ulimit -Sn "$TARGET_LIMIT"' in wrapper
    assert 'exec "$BUILDER" --config electron-builder.yml "$@"' in wrapper
    assert "sign: ./scripts/sign-macos.cjs" in builder
    assert "MACH_O_MAGICS" in signer
    assert "isMachOMagic(magic)" in signer
    assert "withTimestampInterface(configuration" in signer
    assert "osxSign.signAsync(options)" in signer
    assert "macOS sign scan:" in signer
    assert "macOS signing complete:" in signer
    assert "timestamp service is not available" in signer
    assert "macOS timestamp retry:" in signer
    assert "args.includes('--timestamp')" in signer
    assert "prune-runtime-bytecode.sh" in prepare
    assert "-name '*.pyc'" in bytecode_pruner
    assert "-name '*.pyo'" in bytecode_pruner


def test_packaged_artifacts_exclude_maps_and_enable_apple_release_security() -> None:
    builder = (ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8")
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )

    assert '"!**/*.map"' in builder
    assert "copy-product-frontend.sh" in prepare
    copy_frontend = (ROOT / "desktop/scripts/copy-product-frontend.sh").read_text()
    assert "--exclude '*.map'" in copy_frontend
    assert "identity: null" not in builder
    assert "notarize: true" in builder
    notarizer = (ROOT / "desktop/scripts/notarize-macos.mjs").read_text(
        encoding="utf-8"
    )
    assert "'notarytool'," in notarizer
    assert "'submit'," in notarizer
    assert "'--no-wait'," in notarizer
    assert "'info'," in notarizer
    assert "'stapler', 'staple'" in notarizer
    assert "'stapler', 'validate'" in notarizer
    for fuse in (
        "runAsNode: false",
        "enableCookieEncryption: true",
        "enableNodeOptionsEnvironmentVariable: false",
        "enableNodeCliInspectArguments: false",
        "enableEmbeddedAsarIntegrityValidation: true",
        "onlyLoadAppFromAsar: true",
        "grantFileProtocolExtraPrivileges: false",
    ):
        assert fuse in builder


def test_signed_application_embeds_the_public_update_feed_before_signing() -> None:
    builder = (ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8")
    update_config = (ROOT / "desktop/build/app-update.yml").read_text(encoding="utf-8")

    assert "from: build/app-update.yml" in builder
    assert "to: app-update.yml" in builder
    assert "provider: github" in update_config
    assert "owner: PickleLoumal" in update_config
    assert "repo: Vestry-Releases" in update_config
    assert "updaterCacheDirName: vestry-updater" in update_config


def test_embedded_postgres_uses_loopback_tcp_without_unix_sockets() -> None:
    embedded_pg = (ROOT / "vestry/desktop/embedded_pg.py").read_text(encoding="utf-8")

    assert '"unix_socket_directories="' in embedded_pg
    assert "self.sockets_dir" not in embedded_pg


def test_runtime_preserves_main_supported_host_matrix():
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text()
    assert "x86_64)" in prepare
    assert "arm64)" in prepare
    assert 'PBS_PYTHON="3.12.13"' in prepare
    assert "shasum -a 256 --check" in prepare


def test_packaged_backend_verifies_its_self_contained_currency_catalog() -> None:
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )
    verifier = (ROOT / "desktop/scripts/verify-runtime-resources.sh").read_text(
        encoding="utf-8"
    )

    assert "frontend/src/shared/currency-codes.json" not in prepare
    assert "from vestry.ledger.currencies import supported_currency_codes" in verifier
    assert 'if "HKD" not in supported_currency_codes()' in verifier


def test_packaged_backend_requires_current_distribution_notices() -> None:
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )
    verifier = (ROOT / "desktop/scripts/verify-runtime-resources.sh").read_text(
        encoding="utf-8"
    )

    for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        assert f'cp "$REPO_ROOT/{notice}" "$RESOURCES/backend/"' in prepare
    assert "2>/dev/null || true" not in prepare
    assert "for notice in LICENSE THIRD_PARTY_NOTICES.md; do" in verifier
    assert 'cmp -s "$REPO_ROOT/$notice" "$RESOURCES/backend/$notice"' in verifier


def test_packaged_backend_carries_every_runtime_migration_resource() -> None:
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )
    verifier = (ROOT / "desktop/scripts/verify-runtime-resources.sh").read_text(
        encoding="utf-8"
    )
    runtime_migration_sources = list(
        (ROOT / "vestry/infrastructure/runtime_store").glob("*migration.py")
    )
    runtime_migrations = {
        migration_name
        for source in runtime_migration_sources
        for migration_name in re.findall(
            r'/\s*"([0-9][^"]+\.sql)"', source.read_text(encoding="utf-8")
        )
    }

    assert runtime_migrations >= {
        "20260808010000_chat_turn_control.sql",
        "20260816030000_assistant_phase_hardcut_v2.sql",
        "20260816040000_deepseek_reasoning_effort_cutover_v2.sql",
        "20260816050000_automation_model_mode_hardcut_v2.sql",
        "20260816060000_responses_loop_state_v10_hardcut_v2.sql",
    }
    for migration_name in runtime_migrations:
        assert (ROOT / "supabase/migrations" / migration_name).is_file()

    assert (
        "rsync -a --delete --exclude '.DS_Store' "
        '\\\n  "$REPO_ROOT/supabase/migrations/" '
        '"$RESOURCES/backend/supabase/migrations/"' in prepare
    )
    assert (
        'diff -qr "$REPO_ROOT/supabase/migrations" '
        '"$RESOURCES/backend/supabase/migrations"' in verifier
    )


def test_packaged_pgembed_runtime_keeps_its_loader_relative_dylibs() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project_dependencies = project["project"]["dependencies"]
    desktop_dependencies = project["project"]["optional-dependencies"]["desktop"]
    runtime_build_dependencies = project["dependency-groups"]["desktop-runtime-build"]
    release_test_dependencies = project["dependency-groups"]["desktop-release-test"]
    dev_dependencies = project["dependency-groups"]["dev"]
    benchmark_dependencies = project["dependency-groups"]["benchmark"]
    runtime_lock = (ROOT / "desktop/requirements-runtime.lock").read_text(
        encoding="utf-8"
    )
    runtime_build_lock = (ROOT / "desktop/requirements-runtime-build.lock").read_text(
        encoding="utf-8"
    )
    release_test_lock = (ROOT / "desktop/requirements-release-test.lock").read_text(
        encoding="utf-8"
    )
    prepare = (ROOT / "desktop/scripts/prepare-resources.sh").read_text(
        encoding="utf-8"
    )
    builder = (ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")
    runtime_verifier = (ROOT / "desktop/scripts/verify-runtime-resources.sh").read_text(
        encoding="utf-8"
    )
    pg_contrib_installer = (ROOT / "desktop/scripts/install-pg-contrib.sh").read_text(
        encoding="utf-8"
    )
    pg_trgm_installer = (ROOT / "desktop/scripts/install-pg-trgm.sh").read_text(
        encoding="utf-8"
    )
    bytecode_pruner = (ROOT / "desktop/scripts/prune-runtime-bytecode.sh").read_text(
        encoding="utf-8"
    )

    assert not (ROOT / "requirements.txt").exists()
    assert not (ROOT / "desktop/requirements-runtime.in").exists()
    assert not (ROOT / "desktop/requirements-release-test.in").exists()
    assert project["project"]["requires-python"] == ">=3.12"
    assert desktop_dependencies == ["pgembed==0.2.0"]
    assert runtime_build_dependencies == [
        "setuptools==80.9.0",
        "wheel==0.45.1",
    ]
    assert release_test_dependencies == [
        "pytest>=8.0.0",
        "pytest-asyncio>=0.23.0",
    ]
    assert {"include-group": "desktop-release-test"} in dev_dependencies
    assert not any(
        isinstance(dependency, str)
        and dependency.startswith(("pytest>", "pytest-asyncio>"))
        for dependency in dev_dependencies
    )
    assert "openbb>=4.0.0" in project_dependencies
    assert "openai>=3.41.0" in project_dependencies
    assert "pydantic-core>=2.0.0" in project_dependencies
    assert "python-multipart>=0.0.20" in project_dependencies
    assert "websockets>=15.0.0" in project_dependencies
    assert not any(
        dependency.startswith("tenacity") for dependency in project_dependencies
    )
    assert not any(
        dependency.startswith("chromadb") for dependency in benchmark_dependencies
    )
    assert any(
        dependency.startswith("fastmcp") for dependency in benchmark_dependencies
    )
    assert "pgembed==0.2.0" in runtime_lock
    assert "multitasking==0.0.12" in runtime_lock
    assert "2fba2fa8ed8c4b85e227c5dd7dc41c7d658de3b6f247927316175a57349b84d1" in (
        runtime_lock
    )
    assert "openai==" in runtime_lock
    assert "pydantic-core==" in runtime_lock
    assert "setuptools==80.9.0" in runtime_build_lock
    assert "wheel==0.45.1" in runtime_build_lock
    assert "--hash=sha256:" in runtime_build_lock
    assert (
        "uv export --locked --only-group desktop-runtime-build --no-emit-project"
        in runtime_build_lock
    )
    assert "chromadb==" not in runtime_lock
    assert "fastmcp==" not in runtime_lock
    assert "--hash=sha256:" in runtime_lock
    assert "export --locked --no-dev --extra desktop --no-emit-project" in runtime_lock
    assert "pytest==" in release_test_lock
    assert "pytest-asyncio==" in release_test_lock
    assert (
        "uv export --locked --only-group desktop-release-test --no-emit-project"
        in release_test_lock
    )
    assert 'DESKTOP_RUNTIME_LOCK="$DESKTOP_DIR/requirements-runtime.lock"' in prepare
    assert (
        'DESKTOP_RUNTIME_BUILD_LOCK="$DESKTOP_DIR/requirements-runtime-build.lock"'
        in prepare
    )
    assert '"$DESKTOP_RUNTIME_LOCK"' in prepare
    assert '"$DESKTOP_RUNTIME_BUILD_LOCK"' in prepare
    assert "--require-hashes" in prepare
    assert "--only-binary=:all:" in prepare
    assert "--no-binary=multitasking" in prepare
    assert "--no-build-isolation" in prepare
    assert "pip uninstall --yes setuptools wheel" in prepare
    assert "--no-deps" in prepare
    assert "DESKTOP_DEV_REQUIREMENTS_PATTERN=" not in prepare
    assert 'grep -Ev "$DESKTOP_DEV_REQUIREMENTS_PATTERN"' not in prepare
    assert 'PG_DYLIB_ROOT="$PG_PACKAGE_ROOT/.dylibs"' in prepare
    assert 'rsync -a "$PG_DYLIB_ROOT/" "$RESOURCES/.dylibs/"' in prepare
    assert (
        'bash "$SCRIPT_DIR/copy-product-frontend.sh" '
        '\\\n    "$REPO_ROOT/frontend/dist" "$RESOURCES/frontend"' in prepare
    )
    assert 'rm -rf "$PG_ROOT" "$PG_DYLIB_ROOT"' in prepare
    assert "pg_duckdb*.dylib" in prepare
    assert "pg_search*.dylib" in prepare
    assert "pg_textsearch*.dylib" in prepare
    assert "vectorscale*.dylib" in prepare
    assert "-name 'vector.dylib'" not in prepare
    assert "-name 'vector.control'" not in prepare
    assert "-name 'vector--*'" not in prepare
    assert '"$RESOURCES/pg/include"' in prepare
    assert "-name '*.a' -delete" in prepare
    assert '"$RESOURCES/pg/bin/initdb" --version' in prepare
    assert (
        'bash "$SCRIPT_DIR/install-pg-contrib.sh" '
        '"$RESOURCES/pg/bin/pg_config" pg_trgm pgcrypto' in prepare
    )
    assert "ftp.postgresql.org/pub/source" in pg_contrib_installer
    assert "shasum -a 256 --check" in pg_contrib_installer
    assert 'USE_PGXS=1 \\\n    PG_CONFIG="$PG_CONFIG_WRAPPER"' in pg_contrib_installer
    assert "pgcrypto" in pg_contrib_installer
    assert "@loader_path/../../../.dylibs/libcrypto.3.dylib" in pg_contrib_installer
    assert "PG_DYLIB_ALIAS" in pg_contrib_installer
    assert "libssl.3.dylib" in pg_contrib_installer
    assert "libcrypto.3.dylib" in pg_contrib_installer
    assert "install-pg-contrib.sh" in pg_trgm_installer
    assert "pgcrypto.dylib" in prepare
    assert "pgcrypto.control" in prepare
    assert "pruning non-runtime Python assets" in prepare
    assert "-name tests -o -name test" in prepare
    assert '"$RESOURCES/python/share/jupyter"' in prepare
    assert '"$RESOURCES/python/include"' in prepare
    assert '"$RESOURCES/python/bin/ruff"' not in prepare
    assert '"$PYTHON_STDLIB/idlelib"' in prepare
    assert '"$PYTHON_STDLIB/tkinter"' in prepare
    assert '"$RESOURCES/python/lib/tcl9.0"' in prepare
    assert '"$RESOURCES/python/lib/tk9.0"' in prepare
    assert 'test ! -d "$PYTHON_SITE_PACKAGES/pgembed/pginstall"' in runtime_verifier
    assert 'test ! -d "$PYTHON_SITE_PACKAGES/pgembed/.dylibs"' in runtime_verifier
    assert (
        'test ! -e "$RESOURCES/pg/lib/postgresql/pg_search.dylib"' in runtime_verifier
    )
    assert (
        'test ! -e "$RESOURCES/pg/lib/postgresql/pg_duckdb.dylib"' in runtime_verifier
    )
    assert "dev_only_packages=(" in runtime_verifier
    assert "setuptools" in runtime_verifier
    assert "wheel" in runtime_verifier
    assert '"$PYTHON" -m pip show "$package"' in runtime_verifier
    assert '"$PYTHON" -m pip check' in runtime_verifier
    assert "PYTHONDONTWRITEBYTECODE=1" in runtime_verifier
    assert "generated Python bytecode remains in desktop runtime" in runtime_verifier
    assert "generated Python bytecode remains after pruning" in bytecode_pruner
    assert '"$RESOURCES/python/bin/ruff" --version' in runtime_verifier
    assert "third-party test tree remains in desktop runtime" in runtime_verifier
    assert "non-runtime Python asset remains" in runtime_verifier
    assert "from: resources/.dylibs\n    to: .dylibs" in builder
    for tool in (
        "initdb",
        "postgres",
        "pg_isready",
        "psql",
        "createdb",
        "pg_dump",
        "pg_restore",
    ):
        assert tool in runtime_verifier
    assert "postgres.ensure_running()" in runtime_verifier
    assert '"vector"' in runtime_verifier
    assert "create_snapshot(" in runtime_verifier
    assert "restore_snapshot(" in runtime_verifier
    assert "20260930010000_memory_v2_hardcut.sql" in runtime_verifier
    assert "embedding::text" in runtime_verifier
    assert '"pg_trgm"' in runtime_verifier
    assert '"pgcrypto"' in runtime_verifier
    assert "similarity('vestry', 'vestry')" in runtime_verifier
    assert "encode(digest('vestry', 'sha256'), 'hex')" in runtime_verifier
    assert (
        "25a25f4373dd971bb919fe13707a09a5dd1ae3c12844f148a0af0affba50e451"
        in runtime_verifier
    )
    assert workflow.index("verify-runtime-resources.sh") < workflow.index(
        "Build and sign macOS application"
    )
    serve = (ROOT / "vestry/desktop/serve.py").read_text(encoding="utf-8")
    memory = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text(
        encoding="utf-8"
    )
    assert "error=required extension pgcrypto is unavailable in vestry_rag" in serve
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto" in memory
    assert "pg_available_extensions" not in memory


@pytest.mark.skipif(
    not shutil.which("rsync"), reason="requires the release runner's rsync"
)
def test_runtime_cache_copy_isolated_and_mirrors_stale_files(tmp_path: Path) -> None:
    source, target = tmp_path / "source", tmp_path / "target"
    target.mkdir()
    for name in ("python", "pg", ".dylibs", "node", "pdf", "spreadsheets"):
        (source / name).mkdir(parents=True)
        (source / name / "runtime").write_text("original")
    link = source / "python" / "python3"
    link.symlink_to("runtime")
    command = [
        "bash",
        str(ROOT / "desktop/scripts/copy-runtime-cache.sh"),
        source,
        target,
    ]
    subprocess.run(command, check=True)
    assert (target / "python" / "python3").readlink() == link.readlink()
    (target / "python" / "runtime").write_text("changed independently")
    assert link.read_text() == "original"
    (target / "pdf" / "obsolete").touch()
    subprocess.run(command, check=True)
    assert (target / "python" / "runtime").read_text() == "original"
    assert not (target / "pdf" / "obsolete").exists()


def test_release_workflow_uses_external_content_addressed_runtime_cache() -> None:
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")

    assert "Restore deterministic desktop runtime" in workflow
    assert "Persist deterministic desktop runtime" in workflow
    assert "actions/cache@" not in workflow
    assert "actions/upload-artifact@" not in workflow
    assert "actions/download-artifact@" not in workflow
    workspace = (ROOT / "desktop/scripts/release-workspace.mjs").read_text()
    assert "release-workspace.mjs prepare" in workflow
    assert "realpathSync(process.env.VESTRY_RELEASE_ROOT)" in workspace
    assert "/Volumes/" in workspace
    assert "VESTRY_RUNTIME_CACHE_ROOT" in workflow
    assert "macOS-ARM64-${cache_key}" in workflow
    assert "node desktop/scripts/runtime-cache-key.mjs ." in workflow
    assert 'copy-runtime-cache.sh "$cache_entry" desktop/resources' in workflow
    assert 'copy-runtime-cache.sh desktop/resources "$temporary_cache"' in workflow
    cache_script = (ROOT / "desktop/scripts/runtime-cache-key.mjs").read_text()
    assert "uv.lock" not in cache_script
    assert "desktop/requirements-runtime-build.lock" in cache_script
    assert "desktop/requirements-runtime.lock" in cache_script
    assert "desktop/scripts/prepare-resources.sh" in cache_script
    assert "desktop/scripts/prune-runtime-bytecode.sh" in cache_script
    assert "steps.desktop-runtime-cache.outputs.cache-hit" in workflow
    assert "--skip-python" in workflow
    installed = workflow.split("- name: Verify downloaded signed application", 1)[
        1
    ].split("- name: Smoke-test packaged local runtime", 1)[0]
    assert 'spctl --assess --type execute --verbose=2 "$installed_app"' in installed
    assert 'VESTRY_CODESIGN_CONCURRENCY: "4"' in workflow
    assert "desktop/requirements-release-test.lock" in workflow
    assert 'release_test_site="${RUNNER_TEMP}/vestry-release-test-site"' in workflow
    assert '--target "$release_test_site"' in workflow
    assert 'VESTRY_PG_BIN="$PWD/desktop/resources/pg/bin"' in workflow
    assert 'PYTHONPATH="$release_test_site"' in workflow
    assert 'PYTHONDONTWRITEBYTECODE: "1"' in workflow
    assert workflow.index("Finalize deterministic desktop runtime") < workflow.index(
        "Persist deterministic desktop runtime"
    )


def test_desktop_main_validates_ipc_senders_and_denies_permissions() -> None:
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")

    assert "assertTrustedIpcSender" in main
    assert "event.senderFrame" in main
    assert "setPermissionRequestHandler" in main
    assert "setPermissionCheckHandler" in main
    assert "CORS_ALLOWED_ORIGINS" in main


def test_telemetry_preferences_update_without_restarting_the_sidecar() -> None:
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")
    handler = main.split(
        "registerTrustedIpcHandler('telemetry:preferences:set'",
        1,
    )[1].split(
        "registerTrustedIpcHandler('menu-bar:preferences:get'",
        1,
    )[0]

    assert "writeTelemetryPreferences(nextPreferences)" in handler
    assert "sidecar.restart" not in handler
    assert "VESTRY_TELEMETRY_PREFERENCES_FILE" in main
    assert "VESTRY_RUNTIME_MODE: 'local_app'" in main
    assert "SENTRY_PRODUCT_ANALYTICS" not in main
    assert "SENTRY_CRASH_REPORTS" not in main


def test_desktop_sentry_initializes_dormant_before_electron_ready() -> None:
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")
    initializer = main.split(
        "function initializeDesktopSentry(): void",
        1,
    )[1].split(
        "\n}\n\nlet mainWindow",
        1,
    )[0]
    handler = main.split(
        "registerTrustedIpcHandler('telemetry:preferences:set'",
        1,
    )[1].split(
        "registerTrustedIpcHandler('menu-bar:preferences:get'",
        1,
    )[0]

    pre_init_guard = initializer.split("Sentry.init(", 1)[0]
    assert "!readTelemetryPreferences().crashReports" not in pre_init_guard
    assert "if (!readTelemetryPreferences().crashReports) return null" in initializer
    assert "initializeDesktopSentry()" not in handler
    assert main.index("initializeDesktopSentry()") < main.index("app.whenReady()")
    assert "app.setAppLogsPath(path.join(resolvedHeadlessDataHome, 'logs'))" in main


def test_desktop_sidecar_protocol_matches_across_processes() -> None:
    sidecar = (ROOT / "desktop/src/sidecar.ts").read_text(encoding="utf-8")
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")
    health = (ROOT / "vestry/presentation/routers/health.py").read_text(
        encoding="utf-8"
    )
    smoke = (ROOT / "desktop/scripts/smoke-packaged.sh").read_text(encoding="utf-8")

    assert "DESKTOP_SIDECAR_PROTOCOL = 3" in sidecar
    assert "DESKTOP_SIDECAR_PROTOCOL = 3" in health
    assert "`http://127.0.0.1:${apiPort}/ready`" in sidecar
    assert "await waitForHealth(`http://127.0.0.1:${status.apiPort}/ready`)" in main
    assert "http://127.0.0.1:${smoke_port}/ready" in smoke


def test_desktop_ready_is_announced_only_after_required_startup() -> None:
    launcher = (ROOT / "vestry/desktop/serve.py").read_text(encoding="utf-8")
    app = (ROOT / "vestry/presentation/app.py").read_text(encoding="utf-8")

    main = launcher.split("def main(", 1)[1]
    assert '_announce("VESTRY_DESKTOP_READY"' not in main
    assert 'os.environ["VESTRY_DESKTOP_API_PORT"]' in main
    server = (ROOT / "vestry/desktop/server.py").read_text(encoding="utf-8")
    assert "await initialize_runtime_store()" in app
    assert "VESTRY_DESKTOP_READY" not in app
    assert server.index("await super().startup(sockets=sockets)") < server.index(
        'print(f"VESTRY_DESKTOP_READY port={api_port}"'
    )


def test_release_workflow_uses_sentry_aware_signed_packaging() -> None:
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")
    config_builder = (ROOT / "desktop/scripts/prepare-public-app-config.mjs").read_text(
        encoding="utf-8"
    )
    secret_preflight = workflow.split("- name: Validate release secrets", 1)[1].split(
        "- name: Install JavaScript dependencies", 1
    )[0]
    assert "npm test --prefix desktop" in workflow
    assert "test -s desktop/dist/main.js" in workflow
    assert "npm run sentry:sourcemaps --prefix desktop" in workflow
    assert "npm run electron-builder --prefix desktop --" in workflow
    assert workflow.index("Build Electron and upload source maps") < workflow.index(
        "Build and sign macOS application"
    )
    assert workflow.index("Build and sign macOS application") < workflow.index(
        "Submit and monitor Apple notarization"
    )
    assert workflow.index("Submit and monitor Apple notarization") < workflow.index(
        "Package notarized DMG and ZIP"
    )
    assert "--mac --arm64 --dir" in workflow
    assert "--config.mac.notarize=false" in workflow
    assert "node desktop/scripts/notarize-macos.mjs" in workflow
    assert "--prepackaged release/mac-arm64/Vestry.app" in workflow
    assert "VESTRY_NOTARIZATION_TIMEOUT_MINUTES" in workflow
    assert "VESTRY_NOTARIZATION_POLL_SECONDS" in workflow
    assert "VESTRY_NOTARIZATION_STATE" in workflow
    assert "--restore-if-available" in workflow
    assert 'VESTRY_NOTARIZATION_TIMEOUT_MINUTES: "360"' in workflow
    assert "--publish never" in workflow
    assert "SENTRY_RENDERER_PROJECT" in workflow
    assert "SENTRY_DESKTOP_PROJECT" in workflow
    assert "CSC_LINK" in workflow
    signing_keychain = (
        ROOT / "desktop/scripts/prepare-macos-signing-keychain.mjs"
    ).read_text(encoding="utf-8")
    prepare_signing = workflow.split("- name: Prepare macOS signing keychain", 1)[
        1
    ].split("- name: Build and sign macOS application", 1)[0]
    sign_application = workflow.split("- name: Build and sign macOS application", 1)[
        1
    ].split("- name: Clean macOS signing keychain", 1)[0]
    clean_signing = workflow.split("- name: Clean macOS signing keychain", 1)[1].split(
        "- name: Submit and monitor Apple notarization", 1
    )[0]
    assert "CSC_LINK: ${{ secrets.CSC_LINK }}" in prepare_signing
    assert "CSC_KEY_PASSWORD: ${{ secrets.CSC_KEY_PASSWORD }}" in prepare_signing
    assert (
        "CSC_KEYCHAIN: ${{ steps.signing-keychain.outputs.path }}" in sign_application
    )
    assert "CSC_LINK" not in sign_application
    assert "CSC_KEY_PASSWORD" not in sign_application
    assert "always() && steps.signing-keychain.outcome == 'success'" in clean_signing
    assert "set-key-partition-list" in signing_keychain
    assert (
        "certificatePassword"
        not in signing_keychain.split("'set-key-partition-list'", 1)[1].split("]", 1)[0]
    )
    assert (
        "keychainPassword"
        in signing_keychain.split("'set-key-partition-list'", 1)[1].split("]", 1)[0]
    )
    assert workflow.index("Prepare macOS signing keychain") < workflow.index(
        "Build and sign macOS application"
    )
    assert workflow.index("Build and sign macOS application") < workflow.index(
        "Clean macOS signing keychain"
    )
    assert "APPLE_API_KEY" in workflow
    assert 'test "$(uname -m)" = "arm64"' in workflow
    for renderer_secret in (
        "VITE_SUPABASE_URL",
        "VITE_SUPABASE_PUBLISHABLE_KEY",
        "VITE_SENTRY_DSN",
    ):
        assert renderer_secret in secret_preflight
    for desktop_secret in ("SENTRY_DESKTOP_DSN", "SENTRY_SIDECAR_DSN"):
        assert desktop_secret in secret_preflight
    assert "DESKTOP_APP_CONFIG_JSON" not in workflow
    assert (
        "node desktop/scripts/prepare-public-app-config.mjs "
        "desktop/config/app-config.json"
    ) in workflow
    assert ".ingest.de.sentry.io" in config_builder
    assert "Sentry DSNs must share one DE ingestion host" in config_builder
    assert "must not contain control characters" in config_builder
    assert 'asar list "$app_resources/app.asar"' in workflow
    assert '"$app_resources/python"' in workflow
    assert '"$app_resources/pg"' in workflow
    assert "-name '*.map'" in workflow
    assert "permissions:\n  contents: read" in workflow
    package_job = workflow.split("  package-macos:", 1)[1]
    assert "permissions:\n      contents: write" in package_job
    assert "sync-release-version.mjs" in workflow
    assert "npm run typecheck --prefix desktop" in workflow
    assert "npm run test:desktop-release --prefix frontend" in workflow
    assert "tests/test_ai_usage.py" in workflow
    assert "tests/test_telemetry_consent.py" in workflow
    assert "audit-package-lock.mjs" not in workflow
    assert "prepare-update-manifest.mjs" in workflow
    assert "Smoke-test packaged local runtime" in workflow
    assert "Install signed DMG for verification" in workflow
    assert 'mount_point="$(mktemp -d /private/tmp/vestry-dmg.XXXXXX)"' in workflow
    assert 'mount_point="${RUNNER_TEMP}/vestry-dmg"' not in workflow
    assert "trap cleanup_mount EXIT" in workflow
    assert 'rmdir "$mount_point"' in workflow
    assert "Launch installed application" not in workflow
    assert (
        workflow.index("- name: Smoke-test packaged local runtime")
        < workflow.index(
            "- name: Verify installed application signature after runtime probes"
        )
        < workflow.index("- name: Publish GitHub release and updater feed")
    )
    upgrade = (ROOT / "desktop/scripts/e2e-full-update.mjs").read_text()
    assert "VESTRY_DESKTOP_DATA_HOME: home" in upgrade
    assert "VESTRY_DESKTOP_HEADLESS: '1'" in upgrade
    assert "(await ready())?.desktop_build_id === newVersion" in upgrade
    assert "installed application signature remains valid after startup" in upgrade
    assert "DESKTOP_SMOKE_EMAIL" in secret_preflight
    assert "DESKTOP_SMOKE_PASSWORD" in secret_preflight
    assert workflow.index("Validate release secrets") < workflow.index(
        "Install JavaScript dependencies"
    )
    # The smoke sequence lives in a shared script so CI and local runs stay
    # identical; the workflow must invoke it against the installed .app and
    # the script must keep the auth-exchange and ledger read steps.
    assert "bash desktop/scripts/smoke-packaged.sh" in workflow
    assert '--app "${VESTRY_RELEASE_PROBE_ROOT}/Applications/Vestry.app"' in workflow
    smoke_script = (ROOT / "desktop/scripts/smoke-packaged.sh").read_text(
        encoding="utf-8"
    )
    assert 'SUPABASE_URL="$SMOKE_SUPABASE_URL"' in smoke_script
    assert '-X POST "http://127.0.0.1:${smoke_port}/auth/session"' in smoke_script
    assert '"http://127.0.0.1:${smoke_port}/auth/me"' in smoke_script
    assert "curated_memory" not in smoke_script
    assert ".capabilities.dream_profile == true" in smoke_script
    assert '"http://127.0.0.1:${smoke_port}/memory/dream/profile"' in smoke_script
    assert '"http://127.0.0.1:${smoke_port}/memory/status"' in smoke_script
    assert '"http://127.0.0.1:${smoke_port}/ledgers"' in smoke_script
    assert 'name: "Vestry packaged smoke cash"' in smoke_script
    account_write = smoke_script.split(
        'echo "==> POST /accounts/ seeded currency path"', maxsplit=1
    )[1].split('echo "==> GET /accounts/ verifies persisted seeded data"', maxsplit=1)[
        0
    ]
    assert '-H "X-Vestry-User: 1"' in account_write
    assert '"http://127.0.0.1:${smoke_port}/accounts/"' in account_write
    assert "/budgets/plan?month=${smoke_month}&as_of_date=${smoke_date}" in smoke_script
    assert "/agents/sessions?limit=25" in smoke_script
    assert "session history response must be an array" in smoke_script
    assert "remove_work_dir()" in smoke_script
    assert 'if rm -rf "$work_dir" 2>/dev/null; then' in smoke_script
    assert "failed to remove smoke home after PostgreSQL shutdown" in smoke_script
    assert "gh release upload" in workflow
    assert "echo latest || echo beta" in workflow
    assert 'manifest="$UPDATE_CHANNEL-mac.yml"' in workflow
    assert "RELEASE_CHANNEL" in workflow
    assert workflow.count("runs-on: [self-hosted, macOS, ARM64, vestry-release]") == 1
    assert "runs-on: macos-" not in workflow
    assert "runs-on: ubuntu-" not in workflow


def test_dependency_audits_run_independently_on_changes_and_daily() -> None:
    import yaml

    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/dependency-audit.yml").read_text()
    )
    triggers = workflow[True]  # YAML 1.1 reads the GitHub `on` key as a bool.
    assert triggers["schedule"]
    assert "workflow_dispatch" in triggers
    audit = workflow["jobs"]["audit"]
    assert audit["runs-on"] == "ubuntu-latest"
    assert workflow["permissions"] == {"contents": "read"}
    for package in (
        "desktop",
        "frontend",
        "packages/runtime-contracts",
        "packages/telemetry",
    ):
        assert package in audit["strategy"]["matrix"]["package"]
        assert f"{package}/package-lock.json" in triggers["pull_request"]["paths"]
    commands = [step.get("run", "") for step in audit["steps"]]
    assert any("--omit-dev --level high" in command for command in commands)
    assert any("--level critical" in command for command in commands)
    assert all(not step.get("continue-on-error") for step in audit["steps"])


def test_desktop_release_ui_tests_serialize_files_without_relaxing_timeouts() -> None:
    package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
    release_test = package["scripts"]["test:desktop-release"]

    assert "--no-file-parallelism" in release_test
    assert "testTimeout" not in release_test
    assert package["scripts"]["test"] == "vitest run"


def test_git_handoff_and_release_do_not_depend_on_linear() -> None:
    # Scope this to development instructions and automation. Historical handoffs
    # and product fixtures may legitimately name third-party services.
    sources = (
        "AGENTS.md",
        "CLAUDE.md",
        "ROADMAP.md",
        "desktop/RELEASE_RUNBOOK.md",
        ".cursor/rules/project-rules/*.mdc",
        ".agents/skills/vestry-*/**/*.md",
        ".agents/skills/vestry-desktop-release/scripts/*.sh",
        ".github/workflows/*.y*ml",
        "desktop/scripts/*.*js",
        "desktop/scripts/*.py",
        "desktop/scripts/*.sh",
    )
    dependency = re.compile(
        r"(?i)linear\.app|linear[_-](?:release|access|api|token|issue|team)|"
        r"mcp__\w*linear|\blinear (?:issue|project|team|sync)|VES-\d"
    )
    for pattern in sources:
        for file in ROOT.glob(pattern):
            assert not dependency.search(file.read_text()), file.relative_to(ROOT)
    assert not (ROOT / "desktop/scripts/sync-linear-release.sh").exists()


def test_release_uses_one_checkout_and_cleans_only_after_verified_publication() -> None:
    import yaml

    directory = ROOT / ".github/workflows"
    release = yaml.safe_load((directory / "desktop-beta.yml").read_text())
    finalize = yaml.safe_load((directory / "desktop-release-finalize.yml").read_text())
    assert release["concurrency"] == finalize["concurrency"]
    assert not release["concurrency"]["cancel-in-progress"]
    assert list(release["jobs"]) == ["package-macos"]
    steps = release["jobs"]["package-macos"]["steps"]
    (checkout,) = [
        s for s in steps if s.get("uses", "").startswith("actions/checkout@")
    ]
    assert checkout["with"]["fetch-depth"] == 0
    assert not checkout["with"]["persist-credentials"]
    assert [step["name"] for step in steps[-5:]] == [
        "Publish GitHub release and updater feed",
        "Advance standard updater channel after publishing artifacts",
        "Finalize immutable source tag",
        "Reclaim release probe files",
        "Clean completed release recovery state",
    ]
    assert all(
        "if" not in s and not s.get("continue-on-error")
        for s in steps[-5:-2] + steps[-1:]
    )
    assert steps[-2]["if"] == "always() && steps.release-isolation.outcome == 'success'"
    assert steps[-2]["run"].endswith("release-workspace.mjs prune")
    assert steps[-1]["run"].endswith("release-workspace.mjs cleanup")
    assert finalize["permissions"] == {"contents": "read", "actions": "read"}
    final_steps = finalize["jobs"]["finalize"]["steps"]
    assert final_steps[-2]["name"] == "Verify immutable tag and published assets"
    assert "if" not in final_steps[-2] and not final_steps[-2].get("continue-on-error")
    assert final_steps[-1] == steps[-1]
    for step in final_steps:
        assert not re.search(
            r"electron-builder|notarytool|gh release (create|upload)",
            step.get("run", ""),
        )


def test_release_preflight_without_issue_metadata(tmp_path: Path) -> None:
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/desktop-beta.yml").read_text())
    steps = workflow["jobs"]["package-macos"]["steps"]
    check = next(s for s in steps if s["name"] == "Validate the single release version")
    version = (ROOT / "VERSION").read_text().strip()
    source = "a" * 40
    env = {
        "PATH": os.environ["PATH"],
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_SHA": source,
        "GITHUB_ENV": str(tmp_path / "env"),
        "RUNNER_TEMP": str(tmp_path),
        "RELEASE_CHANNEL": "beta",
        "ACCEPTED_RECOVERY_SOURCE_SHA": "",
        "GIT_DIR": str(tmp_path / "tags.git"),
    }
    # Isolate local tags from the checkout being tested.
    subprocess.run(["git", "init", "--bare", "-q"], cwd=tmp_path, check=True, env=env)
    for percentage in ("0", "101", "1.5", "", "100"):
        result = subprocess.run(
            ["bash", "-eu", "-o", "pipefail", "-c", check["run"]],
            cwd=ROOT,
            env={**env, "UPDATE_ROLLOUT_PERCENTAGE": percentage},
            capture_output=True,
            text=True,
        )
        if percentage != "100":
            assert result.returncode != 0 and "Rollout percentage" in result.stderr
            assert not (tmp_path / "env").exists()
    assert result.returncode == 0, result.stderr
    assert f"RELEASE_TAG=v{version}" in (tmp_path / "env").read_text()
    assert (
        f"Build provenance: `{source}`"
        in (tmp_path / "vestry-release-notes.md").read_text()
    )


def test_release_audit_accepts_only_source_bound_recovery_and_verified_finalizer() -> (
    None
):
    audit = (
        ROOT / ".agents/skills/vestry-desktop-release/scripts/audit-release.sh"
    ).read_text(encoding="utf-8")

    assert 'if [[ "$run_head" != "$source_sha" ]]' in audit
    assert "Validate requested Accepted recovery state" in audit
    assert "Require requested Accepted recovery" in audit
    assert "Accepted recovery log does not bind RELEASE_SOURCE_SHA" in audit
    assert "Reused accepted and stapled application" in audit
    assert "reused Accepted receipt" in audit
    assert "Verify immutable tag and published assets" in audit
    assert "if (!(line in seen))" in audit
    assert 'finalizer_verified_tag="true"' in audit
    assert "Finalizer verified immutable source tag and assets" in audit


def test_self_hosted_release_is_resumable_and_keeps_user_data_isolated() -> None:
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")
    notarizer = (ROOT / "desktop/scripts/notarize-macos.mjs").read_text(
        encoding="utf-8"
    )
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")

    assert 'test "$GITHUB_REF" = "refs/heads/main"' in workflow
    assert "accepted_recovery_source_sha:" in workflow
    assert '[[ "$ACCEPTED_RECOVERY_SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]]' in workflow
    assert (
        'git merge-base --is-ancestor "$ACCEPTED_RECOVERY_SOURCE_SHA" "$GITHUB_SHA"'
        in workflow
    )
    assert 'git show "${ACCEPTED_RECOVERY_SOURCE_SHA}:VERSION"' in workflow
    assert 'echo "RELEASE_SOURCE_SHA=$source_sha"' in workflow
    assert "Validate requested Accepted recovery state" in workflow
    assert '.status == "Accepted"' in workflow
    assert ".stapled == true" in workflow
    assert (
        "Requested recovery state is not Accepted, stapled, and source-bound"
        in workflow
    )
    assert "steps.notarization-resume.outputs.restored != 'true'" in workflow
    assert "Require requested Accepted recovery" in workflow
    assert (
        "Requested Accepted recovery state was unavailable; "
        "refusing to rebuild or resubmit" in workflow
    )
    assert '--source-sha "$source_sha"' in workflow
    assert '-f "ref=refs/tags/$tag" -f "sha=$RELEASE_SOURCE_SHA"' in workflow
    assert "Persisted Apple submission" in notarizer
    assert "archive SHA-256 mismatch" in notarizer
    assert "Resuming Apple notarization submission" in notarizer
    assert "Refusing to clean incomplete notarization recovery state" in notarizer
    assert "process.env.VESTRY_DESKTOP_DATA_HOME" in main
    assert "process.env.CI === 'true'" in main
    assert "process.env.VESTRY_DESKTOP_HEADLESS === '1'" in main
    assert "app.setPath('userData'" in main
    assert "path.resolve(headlessCiDataHome)" in main
    assert "path.join(resolvedHeadlessDataHome, 'electron')" in main
    assert main.index("app.setPath('userData'") < main.index(
        "app.requestSingleInstanceLock()"
    )
    assert """shell: 'bash --noprofile --norc -eu -o pipefail "{0}"'""" in workflow
    assert "shell: bash" not in workflow


def test_release_actions_are_pinned_to_immutable_commits() -> None:
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")
    action_refs = re.findall(r"^\s+uses:\s+([^#\s]+)", workflow, flags=re.MULTILINE)

    assert action_refs
    for action_ref in action_refs:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", action_ref), action_ref


def test_release_feed_is_real_and_uses_an_explicit_beta_channel() -> None:
    builder = (ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8")

    assert "VESTRY_GITHUB_OWNER" not in builder
    assert "VESTRY_GITHUB_REPO" not in builder
    assert "owner: PickleLoumal" in builder
    assert "repo: Vestry-Releases" in builder
    assert "channel: beta" in builder
    assert "releaseType: prerelease" in builder


@pytest.mark.parametrize("version", ["0.2.4", (ROOT / "VERSION").read_text().strip()])
def test_release_notes_are_rendered_from_the_product_changelog(
    tmp_path: Path, version: str
) -> None:
    workflow = (ROOT / ".github/workflows/desktop-beta.yml").read_text(encoding="utf-8")
    renderer = (ROOT / "desktop/scripts/render-changelog-release-notes.mjs").read_text(
        encoding="utf-8"
    )
    notes_path = tmp_path / "release-notes.md"
    source_sha = "a" * 40

    subprocess.run(
        [
            "node",
            str(ROOT / "desktop/scripts/render-changelog-release-notes.mjs"),
            "--version",
            version,
            "--source-sha",
            source_sha,
            "--output",
            str(notes_path),
        ],
        check=True,
        cwd=ROOT,
    )

    notes = notes_path.read_text(encoding="utf-8")
    assert "## Highlights" in notes
    if version == "0.2.4":
        assert "A library and workspace for every Goal" in notes
    assert f"Build provenance: `{source_sha}`" in notes
    assert "Signed and notarized Vestry" not in notes
    assert "render-changelog-release-notes.mjs" in workflow
    assert workflow.index(
        "node desktop/scripts/render-changelog-release-notes.mjs"
    ) < workflow.index("Build and sign macOS application")
    assert workflow.count('release-assets.mjs publish "$notes_file"') == 1
    assert workflow.index("release-assets.mjs restore") < workflow.index(
        "--prepackaged"
    )
    assert (
        workflow.index("verify-published-upgrade.mjs")
        < workflow.index("release-assets.mjs publish")
        < workflow.index("prepare-channel-feed.mjs")
    )
    assert "node_modules" not in renderer
    assert "createRequire" not in renderer


def test_release_notes_renderer_rejects_dynamic_changelog_expressions() -> None:
    renderer_url = json.dumps(
        (ROOT / "desktop/scripts/render-changelog-release-notes.mjs").as_uri()
    )
    program = f"""
      import {{ parseStaticChangelog }} from {renderer_url}
      const dynamic = `export const CHANGELOG_DATA = [
        release('1.0.0', 'Aug 10, 2026', [], 'Title', process.env.SECRET, [])
      ]`
      try {{
        parseStaticChangelog(dynamic)
        process.exitCode = 1
      }} catch (error) {{
        const message = String(error.message)
        if (!message.includes('Only static function calls are allowed')) {{
          throw error
        }}
      }}
    """

    subprocess.run(
        ["node", "--input-type=module", "--eval", program],
        check=True,
        cwd=ROOT,
    )


def test_javascript_lockfiles_use_only_the_official_npm_registry() -> None:
    allowed_workspace_links = {
        (
            "frontend/package-lock.json",
            "node_modules/@vestry/runtime-contracts",
            "file:../packages/runtime-contracts",
        ),
        (
            "packages/cli/package-lock.json",
            "node_modules/@vestry/runtime-contracts",
            "file:../runtime-contracts",
        ),
    }
    for relative_path in (
        "desktop/package-lock.json",
        "frontend/package-lock.json",
        "packages/cli/package-lock.json",
        "packages/runtime-contracts/package-lock.json",
        "packages/telemetry/package-lock.json",
    ):
        lock = json.loads((ROOT / relative_path).read_text(encoding="utf-8"))
        for package_path, package in lock.get("packages", {}).items():
            resolved = package.get("resolved")
            if resolved:
                if package.get("link") is True:
                    link = (ROOT / relative_path).parent.joinpath(resolved).resolve()
                    assert link.is_dir()
                    continue
                if (relative_path, package_path, resolved) in allowed_workspace_links:
                    continue
                assert resolved.startswith("https://registry.npmjs.org/")


def test_release_runbook_requires_update_and_rollback_drills() -> None:
    runbook = (ROOT / "desktop/RELEASE_RUNBOOK.md").read_text(encoding="utf-8")

    assert "N-1 to N update drill" in runbook
    assert "Rollback and hotfix" in runbook
    assert "pre-migration snapshot" in runbook


def test_desktop_sentry_preserves_opt_in_diagnostics_with_offline_delivery() -> None:
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")

    assert "Sentry.makeElectronOfflineTransport" in main
    boundary = (ROOT / "packages/telemetry/sentry.ts").read_text()
    assert "requestBodyDiagnostics" not in boundary
    assert "hint.attachments = []" in boundary
    assert "shouldSend: delivery.allowed" in main
    assert "shouldStore: delivery.allowed" in main
    assert "if (!readTelemetryPreferences().crashReports) return null" in main
    assert "sendClientReports: true" in main
    assert "profilesSampleRate: 0" in main
    assert "enableLogs: false" in main
    assert "integrations: desktopSentryIntegrations" in main


def test_desktop_license_accepts_modern_supabase_publishable_keys() -> None:
    license_source = (ROOT / "desktop/src/license.ts").read_text(encoding="utf-8")

    assert "config.supabasePublishableKey ?? config.supabaseAnonKey" in license_source


def test_desktop_creates_a_verified_backup_before_pending_migrations() -> None:
    serve = (ROOT / "vestry/desktop/serve.py").read_text(encoding="utf-8")

    backup_index = serve.index("backup_before_pending_migrations")
    migration_index = serve.index("_run_migrations_with_rollback(", backup_index)
    assert backup_index < migration_index
    assert '_capture_exception(exc, stage="backup")' in serve
    assert "restore_snapshot" in serve


def test_desktop_privacy_copy_matches_provider_bound_data_flow() -> None:
    page = (ROOT / "frontend/src/pages/PrivacyDiagnosticsPage.tsx").read_text(
        encoding="utf-8"
    )
    consent = (
        ROOT / "frontend/src/components/feedback/BetaFeedbackProvider.tsx"
    ).read_text(encoding="utf-8")
    inventory = (ROOT / "desktop/DATA_PROCESSING.md").read_text(encoding="utf-8")

    assert "Financial data remains on this device" not in page
    assert "to your selected" in consent
    assert "prompt and context needed for that request" in consent
    assert "hasTelemetryConsent() ? getTelemetryPreferences()" in consent
    assert "DEFAULT_TELEMETRY_CHOICES" in consent
    assert "productAnalytics: true" not in consent
    assert "crashReports: true" not in consent
    assert "start switched off" in inventory
    assert "existing opt-outs remain unchanged" in inventory
    assert "exception types and codes" in inventory
    assert "directly to Sentry DE" in inventory


def test_desktop_runtime_uses_an_install_bound_startup_secret() -> None:
    main = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")
    serve = (ROOT / "vestry/desktop/serve.py").read_text(encoding="utf-8")
    agents = (ROOT / "vestry/presentation/routers/agents.py").read_text(
        encoding="utf-8"
    )

    assert "ensureDesktopStartupToken" in main
    assert "VESTRY_DESKTOP_STARTUP_TOKEN" in main
    assert "httpOnly: true" in main
    assert "install_desktop_startup_guard" in serve
    assert "_desktop_startup_token_valid" in agents


def test_messages_hardened_runtime_has_resource_entitlements():
    import plistlib

    import yaml

    config = yaml.safe_load((ROOT / "desktop/electron-builder.yml").read_text())
    assert config["mac"]["hardenedRuntime"] is True
    for key in ("entitlements", "entitlementsInherit"):
        entitlements = plistlib.loads(
            (ROOT / "desktop" / config["mac"][key]).read_bytes()
        )
        assert (
            entitlements.get("com.apple.security.personal-information.addressbook")
            is True
        )
        assert entitlements.get("com.apple.security.automation.apple-events") is True
    assert config["mac"]["extendInfo"]["NSContactsUsageDescription"]
    assert config["mac"]["extendInfo"]["NSAppleEventsUsageDescription"]
