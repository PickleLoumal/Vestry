#!/usr/bin/env python3
"""Bundle Poppler/Tesseract and their Mach-O closure without Homebrew paths.

Build prerequisites: brew install poppler tesseract tesseract-lang.
The output includes engine/data versions and original hashes for release audits.
No downloads or changes to the host installation are performed by this script.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def bundle(destination: Path):
    if sys.platform != "darwin":
        raise RuntimeError("Desktop PDF native bundling currently targets macOS")
    if destination.exists():
        raise FileExistsError(f"PDF bundle destination must be empty: {destination}")
    (destination / "bin").mkdir(parents=True)
    (destination / "lib").mkdir()
    (destination / "licenses").mkdir()
    prefixes = {
        name: Path(run("brew", "--prefix", name))
        for name in ("poppler", "tesseract", "tesseract-lang")
    }
    copies = {}
    names = {}

    def copy_native(source, target):
        source = source.resolve()
        if source in copies:
            return copies[source]
        if target.name in names and names[target.name] != source:
            raise RuntimeError(f"Native library name collision: {target.name}")
        names[target.name] = source
        copies[source] = target
        shutil.copy2(source, target)
        target.chmod(0o755)
        dependencies = [
            line.strip().split(" (", 1)[0]
            for line in run("otool", "-L", str(source)).splitlines()[1:]
        ]
        rpaths = re.findall(
            r"cmd LC_RPATH\s+cmdsize \d+\s+path (.*?) \(offset",
            run("otool", "-l", str(source)),
        )
        for dependency in dependencies:
            if dependency.startswith(("/usr/lib/", "/System/Library/")):
                continue
            if dependency.startswith("@loader_path/"):
                original = source.parent / dependency.removeprefix("@loader_path/")
            elif dependency.startswith("@rpath/"):
                name = dependency.removeprefix("@rpath/")
                candidates = [source.parent / name]
                for rpath in rpaths:
                    root = Path(rpath.replace("@loader_path", str(source.parent)))
                    candidates.append(root / name)
                original = next((p for p in candidates if p.is_file()), None)
                if original is None:
                    raise RuntimeError(f"Unresolved {dependency} in {source}")
            elif dependency.startswith("/"):
                original = Path(dependency)
            else:
                raise RuntimeError(
                    f"Unresolved native dependency {dependency} in {source}"
                )
            if original.resolve() == source:
                continue  # LC_ID_DYLIB, rewritten below
            child = copy_native(original, destination / "lib" / original.name)
            replacement = (
                "@loader_path/"
                + ("../lib/" if target.parent.name == "bin" else "")
                + child.name
            )
            subprocess.run(
                ["install_name_tool", "-change", dependency, replacement, str(target)],
                check=True,
                capture_output=True,
            )
        if target.suffix == ".dylib":
            subprocess.run(
                [
                    "install_name_tool",
                    "-id",
                    "@loader_path/" + target.name,
                    str(target),
                ],
                check=True,
                capture_output=True,
            )
        # Relocation invalidates the source signature. Release signing replaces
        # this local ad-hoc signature through the existing recursive signer.
        subprocess.run(
            ["codesign", "--force", "--sign", "-", str(target)],
            check=True,
            capture_output=True,
        )
        return target

    for tool in ("pdftoppm", "pdfinfo", "pdftotext", "pdfimages", "pdftocairo"):
        copy_native(prefixes["poppler"] / "bin" / tool, destination / "bin" / tool)
    copy_native(prefixes["tesseract"] / "bin/tesseract", destination / "bin/tesseract")
    tessdata = destination / "share/tessdata"
    tessdata.mkdir(parents=True)
    for name in ("eng", "osd", "chi_sim", "chi_tra"):
        candidates = [
            p / "share/tessdata" / f"{name}.traineddata" for p in prefixes.values()
        ]
        source = next((p for p in candidates if p.is_file()), None)
        if source is None:
            raise FileNotFoundError(
                f"Missing OCR language: {name}; install tesseract-lang"
            )
        shutil.copy2(source, tessdata / source.name)
    # Tesseract's tsv/pdf output configs are runtime data, not just language files.
    shutil.copytree(
        prefixes["tesseract"] / "share/tessdata/configs", tessdata / "configs"
    )
    shutil.copytree(
        prefixes["poppler"] / "share/poppler", destination / "share/poppler"
    )
    (destination / "share/fonts.conf").write_text(
        '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
        "<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir>"
        '<cachedir prefix="xdg">fontconfig</cachedir></fontconfig>\n'
    )

    package_roots = set(prefixes.values())
    for source in copies:
        parents = list(source.parents)
        for parent in parents:
            if parent.parent.parent.name == "Cellar":
                package_roots.add(parent)
                break
    for package in package_roots:
        resolved = package.resolve()
        label = f"{resolved.parent.name}-{resolved.name}"
        for candidate in resolved.iterdir():
            if candidate.is_file() and candidate.name.upper().startswith(
                ("LICENSE", "COPYING", "NOTICE", "AUTHORS")
            ):
                shutil.copy2(
                    candidate, destination / "licenses" / f"{label}-{candidate.name}"
                )
    manifest = {
        "engines": {name: run("brew", "list", "--versions", name) for name in prefixes},
        "native_sources": {
            str(source): hashlib.sha256(source.read_bytes()).hexdigest()
            for source in sorted(copies)
        },
        "files": {
            str(path.relative_to(destination)): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in sorted(destination.rglob("*"))
            if path.is_file()
        },
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    manifest = bundle(Path(sys.argv[1]).resolve())
    print(json.dumps({"status": "ready", "engines": manifest["engines"]}))
