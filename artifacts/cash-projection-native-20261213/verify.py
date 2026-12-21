"""Recalculate the benchmark and check transcribed fields against the daily oracle."""

import json
import runpy
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "cash-projection-ab-20261212"
PREVIOUS = ROOT.parent / "cash-projection-upgrade-20261213"


def project(source, shape):
    if isinstance(shape, dict):
        return {key: project(source[key], value) for key, value in shape.items()}
    return source


def summarize(name, rows):
    delivered = [r for r in rows if r["status"] == "completed"]
    print(
        name,
        "delivered",
        len(delivered),
        "correct",
        sum(r["correct"] for r in rows),
        "qualified",
        sum(r["qualified"] for r in rows),
        "online",
        sum(r.get("verifier") == "passed" for r in rows),
        "saved",
        sum(r.get("proof") == "passed" for r in rows),
        "brief",
        sum(r.get("format_ok") is True for r in rows),
        "revision",
        sum(bool(r.get("successful_revisions")) for r in rows),
        "tool_errors",
        sum(bool(r.get("tool_failed")) for r in rows),
    )
    for case in ("all", "chain", "single", "ledger", "timing", "limit"):
        group = [r for r in delivered if case == "all" or r["case"] == case]
        if not group:
            continue
        print(
            case,
            len(group),
            sum(r["correct"] for r in group),
            sum(r["qualified"] for r in group),
            f"{median(r['duration'] for r in group):.3f}s",
        )


def main():
    truth = runpy.run_path(str(BASE / "oracle.py"))["reference"]()
    prior = json.loads((PREVIOUS / "results.json").read_text())
    runs = json.loads((ROOT / "results.json").read_text())
    assert len(prior) == 22
    summarize("first_attempt", [p["first_attempt"] for p in prior])
    summarize(
        "including_retry", [p.get("separate_retry", p["first_attempt"]) for p in prior]
    )
    for name, batch in runs.items():
        rows = batch["rows"]
        for pair, row in zip(prior, rows, strict=True):
            original = pair["before"]
            for field in ("case", "step", "question", "trial"):
                assert row[field] == original[field]
            expected = original["expected"]
            assert project(truth[row["case"]][row["step"] - 1], expected) == expected
            assert row["correct"] == (
                row["status"] == "completed" and row["observed"] == expected
            )
            assert row["qualified"] == (
                row["correct"]
                and row["format_ok"] is not False
                and row["verifier"] == row["proof"] == "passed"
                and row["numeric_checked"] > 0
            )
            assert row["successful_revisions"] == row["tools"].count("vql_query:revise")
        summarize(name, rows)
        print(batch["usage"])
    replay = json.loads((ROOT / "replay.json").read_text())
    by_key = {(r["trial"], r["case"], r["step"]): r for r in replay}
    assert len(by_key) == len(replay) == 22
    for pair in prior:
        q = pair["before"]
        entry = by_key[q["trial"], q["case"], q["step"]]
        assert entry["observed"] == q["expected"]
    print(
        "replay",
        len(replay),
        "verified deliveries",
        sum(bool(r["verified_delivery"]) for r in replay),
    )


if __name__ == "__main__":
    main()
