#!/usr/bin/env python3
"""Bundle the official LibreOffice app, including its upstream notices."""

import argparse
import hashlib
import json
import platform
import plistlib
import shutil
import subprocess
from pathlib import Path


def prepare(source: Path, destination: Path):
    source = source.resolve(strict=True)
    executable = source / "Contents/MacOS/soffice"
    resources = source / "Contents/Resources"
    for required in (executable, resources / "LICENSE", resources / "NOTICE"):
        if not required.is_file():
            raise FileNotFoundError(
                f"Official LibreOffice component is missing: {required}"
            )
    info = plistlib.loads((source / "Contents/Info.plist").read_bytes())
    version = info["CFBundleShortVersionString"]
    arch = "arm64" if platform.machine() == "arm64" else "x86_64"
    architectures = subprocess.check_output(
        ["lipo", "-archs", str(executable)], text=True
    )
    if arch not in architectures.split():
        raise RuntimeError(
            f"LibreOffice architecture differs from desktop host: {architectures}"
        )
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / "LibreOffice.app"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, symlinks=True)
    # Keep all upstream resources and licenses, including third-party fonts and
    # extensions. The existing inside-out desktop signer owns the nested app.
    manifest = {
        "engine": "LibreOffice",
        "version": version,
        "architecture": arch,
        "executable": "LibreOffice.app/Contents/MacOS/soffice",
        "sha256_before_signing": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "licenses": [
            "LibreOffice.app/Contents/Resources/LICENSE",
            "LibreOffice.app/Contents/Resources/NOTICE",
        ],
        "upstream": "https://www.libreoffice.org/",
        "source": "https://download.documentfoundation.org/libreoffice/src/"
        + ".".join(version.split(".")[:3])
        + "/",
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--source", type=Path, default=Path("/Applications/LibreOffice.app")
    )
    args = parser.parse_args()
    prepare(args.source, args.destination)
