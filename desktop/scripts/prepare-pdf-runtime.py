#!/usr/bin/env python3
"""Install the official Codex Poppler closure using micromamba's explicit lock."""

import hashlib
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / "pdf-runtime-osx-arm64.lock"
TOOLS = ("pdftoppm", "pdfinfo", "pdftotext", "pdfimages", "pdftocairo")


def bundle(destination: Path) -> dict:
    if (sys.platform, platform.machine()) != ("darwin", "arm64"):
        raise RuntimeError("The PDF package lock targets macOS arm64")
    if destination.exists():
        raise FileExistsError(f"PDF bundle destination must be empty: {destination}")
    # micromamba owns artifact validation, extraction and prefix relocation.
    # Its package cache stays beside the build resources on the build volume.
    cache = Path(__file__).resolve().parents[1] / "cache/pdf-micromamba"
    prefix = destination / "poppler"
    subprocess.run(
        [
            "micromamba",
            "--no-rc",
            "--root-prefix",
            str(cache),
            "create",
            "--yes",
            "--prefix",
            str(prefix),
            "--file",
            str(LOCK),
        ],
        check=True,
    )
    (destination / "bin").mkdir()
    # Fontconfig's installed config contains build-prefix font/cache paths.
    # Bind it to macOS fonts and the analysis workspace's existing XDG cache.
    (destination / "fonts.conf").write_text(
        '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
        "<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir>"
        '<cachedir prefix="xdg">fontconfig</cachedir></fontconfig>\n'
    )
    for tool in TOOLS:
        wrapper = destination / "bin" / tool
        wrapper.write_text(
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
            'POPPLER_ROOT="$(cd "${SCRIPT_DIR}/../poppler" && pwd)"\n'
            'export DYLD_FALLBACK_LIBRARY_PATH="${POPPLER_ROOT}/lib'
            '${DYLD_FALLBACK_LIBRARY_PATH:+:${DYLD_FALLBACK_LIBRARY_PATH}}"\n'
            'export FONTCONFIG_FILE="${SCRIPT_DIR}/../fonts.conf"\n'
            f'exec "${{POPPLER_ROOT}}/bin/{tool}" "$@"\n'
        )
        wrapper.chmod(0o755)
    engines = {}
    for record_path in (prefix / "conda-meta").glob("*.json"):
        record = json.loads(record_path.read_text())
        if record["name"] == "poppler":
            engines["poppler"] = f"{record['version']}={record['build']}"
        package = f"{record['name']}-{record['version']}-{record['build']}"
        license_dir = cache / "pkgs" / package / "info" / "licenses"
        if license_dir.is_dir():
            shutil.copytree(license_dir, destination / "licenses" / package)
    shutil.copy2(LOCK, destination / LOCK.name)
    manifest = {
        "source": "OpenAI primary-runtime 26.1104.22356",
        "engines": engines,
        "lock_sha256": hashlib.sha256(LOCK.read_bytes()).hexdigest(),
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    print(json.dumps(bundle(Path(sys.argv[1]).resolve())))
