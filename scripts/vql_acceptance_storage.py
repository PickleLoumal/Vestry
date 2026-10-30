"""External-disk storage and PostgreSQL endpoint for private VQL research runs."""

import io
import json
import os
import subprocess
import tarfile
import tempfile
from datetime import UTC, datetime
from importlib.metadata import distributions
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
STORE = Path(
    os.environ.get(
        "VQL_ACCEPTANCE_STORAGE_ROOT",
        "/Volumes/Pickle Samsung SSD/.codex-artifacts/vql-runtime-20261016",
    )
)
OUT = ROOT / "artifacts/vql-implementation"
DEV = Path.home() / "Library/Application Support/Vestry-Dev"
PG = ROOT / "venv/lib/python3.13/site-packages/pgembed/pginstall/bin"
DATABASE_PORT = 5864
TEMP = STORE / "tmp"
TEMP.mkdir(parents=True, exist_ok=True)
os.environ["TMPDIR"] = str(TEMP)
tempfile.tempdir = str(TEMP)


def database_options():
    return {
        "host": "127.0.0.1",
        "port": DATABASE_PORT,
        "user": "postgres",
        "password": (DEV / "pg_password").read_text().strip(),
    }


def database_dsn(name):
    options = database_options()
    return (
        f"postgresql://postgres:{quote(options['password'], safe='')}"
        f"@127.0.0.1:{DATABASE_PORT}/{name}"
    )


def record_experiment(directory, **conditions):
    """Keep the exact source and conditions before each real-model attempt."""
    directory.mkdir(parents=True)
    tracked = (
        subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
        )
        .decode()
        .split("\0")
    )
    files = sorted(
        {
            name
            for name in tracked
            if name
            and not name.startswith(("artifacts/", "venv/", "node_modules/"))
            and (ROOT / name).is_file()
        }
    )
    reference = (OUT / "source-archive-dictionary" / "baseline.tar").resolve()
    reference.parent.mkdir(exist_ok=True)
    if not reference.exists():
        with tarfile.open(reference, "w") as archive:
            for name in files:
                archive.add(ROOT / name, arcname=name, recursive=False)
    target = directory / "source.tar.zst"
    # zstd's delta stream requires its exact size. Capture tar headers once;
    # stream file bodies without a second full uncompressed archive on disk.
    with tarfile.open(fileobj=io.BytesIO(), mode="w") as headers:
        entries = [(name, headers.gettarinfo(ROOT / name, name)) for name in files]
        source_bytes = 2 * tarfile.BLOCKSIZE + sum(
            len(info.tobuf(headers.format, headers.encoding, headers.errors))
            + (info.size + tarfile.BLOCKSIZE - 1)
            // tarfile.BLOCKSIZE
            * tarfile.BLOCKSIZE
            for _, info in entries
        )
    source_bytes = (
        (source_bytes + tarfile.RECORDSIZE - 1)
        // tarfile.RECORDSIZE
        * tarfile.RECORDSIZE
    )
    with subprocess.Popen(
        [
            "zstd",
            "-q",
            "-T2",
            "-3",
            f"--patch-from={reference}",
            f"--stream-size={source_bytes}",
            "-",
            "-o",
            str(target),
        ],
        stdin=subprocess.PIPE,
    ) as compressor:
        with compressor.stdin, tarfile.open(
            fileobj=compressor.stdin, mode="w|"
        ) as archive:
            for name, info in entries:
                if info.isreg():
                    with (ROOT / name).open("rb") as body:
                        archive.addfile(info, body)
                else:
                    archive.addfile(info)
        returncode = compressor.wait()
        if returncode:
            raise subprocess.CalledProcessError(returncode, compressor.args)
    record = {
        "recorded_at": datetime.now(UTC).isoformat(),
        "git_head": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "source_files": files,
        "source_snapshot": {
            "archive": target.name,
            "compression": "zstandard-delta",
            "reference": os.path.relpath(reference, directory.resolve()),
            "uncompressed_tar_bytes": source_bytes,
        },
        "packages": sorted(
            {
                (distribution.metadata["Name"], distribution.version)
                for distribution in distributions()
            }
        ),
        "database_port": DATABASE_PORT,
        "storage_root": str(STORE),
        **conditions,
    }
    (directory / "experiment.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2)
    )
    return str(directory)
