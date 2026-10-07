"""Compare real OpenAPI exports under one dependency environment before a hot update."""

from __future__ import annotations

import difflib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def export(repo: Path, ref: str, directory: Path) -> dict:
    directory.mkdir()
    archive = directory / "source.tar"
    with archive.open("wb") as output:
        subprocess.run(
            ["git", "-C", str(repo), "archive", "--format=tar", ref, "vestry"],
            stdout=output,
            check=True,
        )
    with tarfile.open(archive) as source:
        source.extractall(directory, filter="data")
    schema = directory / "api.json"
    environment = {
        **os.environ,
        "PYTHONPATH": str(directory),
        "VESTRY_RUNTIME_MODE": "local_app",
        "SUPABASE_URL": "",
        "SENTRY_DSN": "",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "",
        "VESTRY_DATA_HOME": str(directory / "home"),
        "VESTRY_MEMORIES_ROOT": str(directory / "home/memories"),
        "VESTRY_ANALYSIS_WORKSPACE_ROOT": str(directory / "home/analysis"),
        "VESTRY_AUTOMATION_ROOT": str(directory / "home/automations"),
    }
    code = (
        "import json; from pathlib import Path; "
        "from vestry.presentation.app import app; "
        "Path('api.json').write_text(json.dumps(app.openapi(), sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=directory,
        env=environment,
        capture_output=True,
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(f"OpenAPI export failed for {ref}: {result.stderr[-4000:]}")
    value = json.loads(schema.read_text())
    value.get("info", {}).pop("version", None)
    return value


def main() -> None:
    repo, base, candidate = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="vestry-business-api-") as temp:
        left = export(Path(repo).resolve(), base, Path(temp) / "base")
        right = export(Path(repo).resolve(), candidate, Path(temp) / "candidate")
    if left != right:
        before = json.dumps(left, indent=2, sort_keys=True).splitlines()
        after = json.dumps(right, indent=2, sort_keys=True).splitlines()
        diff = list(
            difflib.unified_diff(before, after, fromfile=base, tofile=candidate)
        )
        print("\n".join(diff[:120]), file=sys.stderr)
        raise SystemExit("API contract changed: use a full desktop release")
    print("Business API contract unchanged")


if __name__ == "__main__":
    main()
