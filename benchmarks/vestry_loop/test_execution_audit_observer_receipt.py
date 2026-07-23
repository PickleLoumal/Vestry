from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / "benchmarks/vestry_loop/execution_audit_observer_receipt.json"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def test_execution_audit_observer_receipt_matches_source_bytes() -> None:
    receipt = json.loads(RECEIPT.read_text())
    composition = {
        name: _sha256((ROOT / relative_path).read_bytes())
        for name, relative_path in receipt["source_paths"].items()
    }
    canonical = json.dumps(
        composition,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    assert composition == receipt["composition"]
    assert receipt["execution_audit_observer_sha"] == (
        f"sha256:{_sha256(canonical)}"
    )
