"""Check locked installation and relocated commands without assembling a release."""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def load_script():
    spec = importlib.util.spec_from_file_location(
        "prepare_pdf_runtime", ROOT / "desktop/scripts/prepare-pdf-runtime.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_locked_installer_and_wrappers_survive_relocation(tmp_path, monkeypatch):
    script = load_script()
    calls = []
    original_run = subprocess.run

    def install(command, **_kwargs):
        calls.append(command)
        prefix = Path(command[command.index("--prefix") + 1])
        (prefix / "bin").mkdir(parents=True)
        for tool in script.TOOLS:
            executable = prefix / "bin" / tool
            executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            executable.chmod(0o755)

    monkeypatch.setattr(script.subprocess, "run", install)
    monkeypatch.setattr(script.sys, "platform", "darwin")
    monkeypatch.setattr(script.platform, "machine", lambda: "arm64")
    initial = tmp_path / "build/pdf"
    initial.parent.mkdir()
    manifest = script.bundle(initial)
    monkeypatch.setattr(script.subprocess, "run", original_run)
    assert calls[0][0] == "micromamba"
    assert calls[0][calls[0].index("--file") + 1] == str(script.LOCK)
    assert manifest["lock_sha256"]
    lock = (initial / script.LOCK.name).read_text().splitlines()
    urls = [line for line in lock if line.startswith("https://")]
    assert len(urls) == 46
    assert all(len(url.rsplit("#", 1)[1]) == 64 for url in urls)
    relocated = tmp_path / "Vestry app/pdf"
    relocated.parent.mkdir()
    initial.rename(relocated)
    output = subprocess.check_output(
        [str(relocated / "bin/pdftoppm"), "relative file.pdf", "prefix with spaces"],
        text=True,
    )
    assert output.splitlines() == ["relative file.pdf", "prefix with spaces"]


@pytest.mark.skipif(os.uname().sysname != "Darwin", reason="macOS native runtime")
def test_official_poppler_and_pdfium_cjk_workflow(tmp_path, monkeypatch):
    official = (
        Path.home()
        / ".cache/codex-runtimes/codex-primary-runtime"
        / "dependencies/native/poppler/poppler"
    )
    if not official.is_dir():
        pytest.skip("Official reference runtime is absent")
    script = load_script()

    def use_installed_reference(command, **_kwargs):
        prefix = Path(command[command.index("--prefix") + 1])
        prefix.parent.mkdir(parents=True)
        prefix.symlink_to(official, target_is_directory=True)

    # Test the wrappers against existing upstream binaries; no package install/build.
    with monkeypatch.context() as installer:
        installer.setattr(script.subprocess, "run", use_installed_reference)
        destination = tmp_path / "relocated application/pdf"
        script.bundle(destination)
    monkeypatch.setenv("VESTRY_PDF_RUNTIME", str(destination))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    from vestry.analysis_runtime.pdf_smoke import smoke

    result = smoke()
    assert result["poppler_render"] and result["pdfium_cjk_render"]
