"""Check the transcribed answer fields and compute paired delivery scores offline."""

import json
import runpy
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "cash-projection-ab-20261212"


def select(oracle, fields):
    if isinstance(fields, dict):
        return {k: select(oracle[k], v) for k, v in fields.items()}
    return oracle


def main():
    truth = runpy.run_path(str(BASE / "oracle.py"))["reference"]()
    pairs = json.loads((ROOT / "results.json").read_text())
    prior = json.loads((BASE / "results.json").read_text())
    assert [p["before"]["question"] for p in pairs] == [
        p["new"]["question"] for p in prior if p["new"]["case"] != "guided"
    ]
    assert len(pairs) == 22
    for label in ("before", "first_attempt", "separate_retry"):
        rows = []
        for pair in pairs:
            source = pair["before"]
            row = pair.get(label, pair["first_attempt"])
            assert (row["case"], row["step"]) == (source["case"], source["step"])
            fields = source["expected"]
            expected = select(truth[row["case"]][row["step"] - 1], fields)
            assert fields == expected
            if row["status"] == "completed":
                assert row["question"] == source["question"]
                assert row["correct"] == (row["observed"] == expected)
                assert row["qualified"] == (
                    row["correct"]
                    and row["format_ok"] is not False
                    and row["verifier"] == row["proof"] == "passed"
                    and row["numeric_checked"] > 0
                )
            else:
                assert not row["correct"] and not row["qualified"]
            rows.append(row)
        print(label)
        for case in ("all", "chain", "single", "ledger", "timing", "limit"):
            group = [r for r in rows if case == "all" or r["case"] == case]
            delivered = [r for r in group if r["status"] == "completed"]
            print(
                case,
                f"requested={len(group)}",
                f"delivered={len(delivered)}",
                f"correct={sum(r['correct'] for r in group)}",
                f"qualified={sum(r['qualified'] for r in group)}",
                f"median_seconds={median(r['duration'] for r in delivered):.3f}",
            )


if __name__ == "__main__":
    main()
