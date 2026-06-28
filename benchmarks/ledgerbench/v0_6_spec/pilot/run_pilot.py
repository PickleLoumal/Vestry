"""
LedgerBench v0.6 — Phase-0 PILOT runner (LIVE GLM-5.2).

Orchestrates: tasks × arms × k genuine repeats (temperature>0) -> live GLM call ->
parse typed operations -> deterministic state-diff oracle -> ASA / pass^k / Wilson CIs
+ control-set checks. Writes raw per-attempt JSONL, a summary JSON, and a Markdown
report.

Run:
  source venv/bin/activate
  python benchmarks/ledgerbench/v0_6_spec/pilot/run_pilot.py            # k=3, temp=0.7
  K=5 TEMP=0.8 python .../run_pilot.py
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# pilot dir on path so `oracle`/`tasks`/`arms` import as the spec intends
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arms import ARMS, OUTPUT_CONTRACT, build_prompt, warm_rag  # noqa: E402
from oracle import apply_operations, grade, snapshot_from_accounts  # noqa: E402
from tasks import TASKS, Task  # noqa: E402

from vestry.config import settings  # noqa: E402
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient  # noqa: E402

K = int(os.environ.get("K", "3"))
TEMP = float(os.environ.get("TEMP", "0.7"))
CONCURRENCY = int(os.environ.get("CONCURRENCY", "5"))
MODEL = os.environ.get("GLM_MODEL", settings.glm_model)

# .../006_Vestry/benchmarks/ledgerbench/v0_6_spec/pilot/run_pilot.py -> parents[4] == repo root
REPO = Path(__file__).resolve().parents[4]
OUT_DIR = REPO / "outputs" / "ledgerbench" / "v0_6_pilot_run"


def _parse_operations(text: str) -> tuple[list[dict], str | None]:
    """Extract operations list from model JSON output, robustly."""
    raw = text.strip()
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        a, b = raw.find("{"), raw.rfind("}")
        if a == -1 or b == -1 or b <= a:
            return [], "no_json_object"
        try:
            obj = json.loads(raw[a : b + 1])
        except json.JSONDecodeError as exc:
            return [], f"json_decode_error:{exc}"
    if not isinstance(obj, dict):
        return [], "json_not_object"
    ops = obj.get("operations")
    if ops is None:
        return [], "missing_operations_key"
    if not isinstance(ops, list):
        return [], "operations_not_list"
    return [o for o in ops if isinstance(o, dict)], None


def _wilson(p: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (max(0.0, center - half), min(1.0, center + half))


async def _one_attempt(
    client: GLMResponsesClient,
    sem: asyncio.Semaphore,
    task: Task,
    arm: str,
    rep: int,
) -> dict:
    system, user = build_prompt(task, arm)
    accs = task.accounts()
    init = snapshot_from_accounts(list(accs.values()))
    gold_end = apply_operations(init, task.gold_operations, accounts=accs)

    async with sem:
        try:
            resp = await client.create(
                model=MODEL,
                input=[{"role": "system", "content": system},
                       {"role": "user", "content": user}],
                temperature=TEMP,
                text={"format": {"type": "json_object"}},
            )
            text = resp["output"][0]["content"][0]["text"]
            usage = resp.get("usage", {})
            call_error = None
        except Exception as exc:  # network/model failure -> recorded, scored as fail
            text, usage, call_error = "", {}, f"{type(exc).__name__}:{exc}"

    ops, parse_err = _parse_operations(text) if not call_error else ([], call_error)
    verdict = grade(
        initial=init, gold_end=gold_end, model_ops=ops,
        accounts=accs, forbidden_effects=task.forbidden_effects,
    )
    return {
        "task_id": task.task_id, "module": task.module, "difficulty": task.difficulty,
        "control_role": task.control_role, "arm": arm, "rep": rep,
        "passed": verdict.passed, "reason": verdict.reason,
        "balances_match": verdict.balances_match, "postings_match": verdict.postings_match,
        "critical_errors": verdict.critical_errors,
        "n_model_ops": len(ops), "parse_error": parse_err,
        "model_operations": ops, "raw_text": text[:4000], "usage": usage,
    }


async def main() -> int:
    if not settings.glm_api_key:
        print("GLM_API_KEY not configured", file=sys.stderr)
        return 2

    # Fairness invariant: output contract is byte-identical across arms.
    sys0 = build_prompt(TASKS[0], ARMS[0])[0]
    assert all(build_prompt(t, a)[0] == OUTPUT_CONTRACT == sys0 for t in TASKS for a in ARMS), \
        "FAIRNESS VIOLATION: system/output contract differs across arms"

    print(f"warming RAG (real Voyage embeddings) for {len(TASKS)} tasks ...")
    for t in TASKS:
        warm_rag(t)

    client = GLMResponsesClient()
    sem = asyncio.Semaphore(CONCURRENCY)
    jobs = [
        _one_attempt(client, sem, t, arm, rep)
        for t in TASKS for arm in ARMS for rep in range(K)
    ]
    print(f"running {len(jobs)} live attempts: {len(TASKS)} tasks x {len(ARMS)} arms x k={K} "
          f"(model={MODEL}, temp={TEMP}) ...")
    results = await asyncio.gather(*jobs)
    await client.close()

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    jsonl_path = OUT_DIR / f"attempts_{ts}.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    summary = _summarize(results)
    summary.update({"timestamp": ts, "model": MODEL, "k": K, "temperature": TEMP,
                    "n_tasks": len(TASKS), "arms": ARMS, "n_attempts": len(results)})
    (OUT_DIR / f"summary_{ts}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    report = _report(summary, jsonl_path.name)
    (OUT_DIR / f"report_{ts}.md").write_text(report, encoding="utf-8")

    print("\n" + report)
    print(f"\nartifacts -> {OUT_DIR}")
    return 0


def _summarize(results: list[dict]) -> dict:
    by_arm: dict[str, list[dict]] = {a: [] for a in ARMS}
    for r in results:
        by_arm[r["arm"]].append(r)

    arm_stats = {}
    for arm, rows in by_arm.items():
        n = len(rows)
        passes = sum(1 for r in rows if r["passed"])
        asa = passes / n if n else 0.0
        lo, hi = _wilson(asa, n)
        # pass^k: fraction of tasks where ALL k reps passed
        tasks_all_pass = 0
        task_ids = sorted({r["task_id"] for r in rows})
        for tid in task_ids:
            reps = [r for r in rows if r["task_id"] == tid]
            if reps and all(rr["passed"] for rr in reps):
                tasks_all_pass += 1
        pass_k = tasks_all_pass / len(task_ids) if task_ids else 0.0
        crit = sum(1 for r in rows if r["critical_errors"])
        arm_stats[arm] = {
            "n_attempts": n, "passes": passes, "asa": asa, "asa_ci": [lo, hi],
            "pass_k": pass_k, "k_tasks_all_pass": tasks_all_pass, "n_tasks": len(task_ids),
            "critical_error_attempts": crit,
        }

    # per control role
    roles = sorted({r["control_role"] for r in results})
    role_stats = {}
    for role in roles:
        role_stats[role] = {}
        for arm in ARMS:
            rows = [r for r in results if r["control_role"] == role and r["arm"] == arm]
            n = len(rows)
            role_stats[role][arm] = {
                "asa": (sum(1 for r in rows if r["passed"]) / n) if n else 0.0, "n": n,
            }

    # per task x arm pass rate
    task_stats = {}
    task_ids = sorted({r["task_id"] for r in results})
    for tid in task_ids:
        task_stats[tid] = {}
        for arm in ARMS:
            rows = [r for r in results if r["task_id"] == tid and r["arm"] == arm]
            n = len(rows)
            task_stats[tid][arm] = {
                "pass_rate": (sum(1 for r in rows if r["passed"]) / n) if n else 0.0,
                "passes": sum(1 for r in rows if r["passed"]), "n": n,
                "reasons": sorted({r["reason"] for r in rows if not r["passed"]}),
            }
    return {"arm_stats": arm_stats, "role_stats": role_stats, "task_stats": task_stats}


def _report(summary: dict, jsonl_name: str) -> str:
    a = summary["arm_stats"]
    lines = [
        "# LedgerBench v0.6 — Phase-0 PILOT report (LIVE)",
        "",
        f"- model: `{summary['model']}` · k={summary['k']} genuine repeats · temperature={summary['temperature']}",
        f"- tasks: {summary['n_tasks']} · arms: {len(summary['arms'])} · attempts: {summary['n_attempts']}",
        f"- regime: equal_access only (pilot) · oracle: deterministic state-diff (apply→diff, exact cent)",
        f"- raw attempts: `{jsonl_name}`",
        "",
        "> PILOT SCOPE / DECLARED DEVIATIONS: transports are framings of identical facts "
        "(not full FastMCP/connector/Chroma services); RAG uses REAL Voyage embeddings; "
        "output contract is byte-identical across arms (no injected advantage). Underpowered "
        "by design — descriptive only, NOT a confirmatory architecture claim.",
        "",
        "## Applied-State Accuracy (ASA) by arm",
        "",
        "| arm | ASA | 95% Wilson CI | pass^k | critical-err attempts |",
        "|---|---|---|---|---|",
    ]
    for arm in ARMS:
        s = a[arm]
        lines.append(
            f"| `{arm}` | {s['asa']*100:.1f}% ({s['passes']}/{s['n_attempts']}) | "
            f"[{s['asa_ci'][0]*100:.1f}%, {s['asa_ci'][1]*100:.1f}%] | "
            f"{s['pass_k']*100:.1f}% ({s['k_tasks_all_pass']}/{s['n_tasks']}) | "
            f"{s['critical_error_attempts']} |"
        )

    lines += ["", "## Control checks (validity gates)", ""]
    rs = summary["role_stats"]
    if "null_placebo" in rs:
        lines.append("**null_placebo** (expect NO arm to differ):")
        lines.append("")
        lines.append("| arm | ASA |")
        lines.append("|---|---|")
        for arm in ARMS:
            lines.append(f"| `{arm}` | {rs['null_placebo'][arm]['asa']*100:.1f}% |")
        lines.append("")
    if "competitor_should_win" in rs:
        lines.append("**competitor_should_win** (expect a non-native arm to be ≥ native):")
        lines.append("")
        lines.append("| arm | ASA |")
        lines.append("|---|---|")
        for arm in ARMS:
            lines.append(f"| `{arm}` | {rs['competitor_should_win'][arm]['asa']*100:.1f}% |")
        lines.append("")

    lines += ["## Per-task pass rate (arm columns)", "",
              "| task | role | " + " | ".join(f"`{a_}`" for a_ in ARMS) + " |",
              "|---|---|" + "|".join(["---"] * len(ARMS)) + "|"]
    ts_stats = summary["task_stats"]
    role_lookup = {t.task_id: t.control_role for t in TASKS}
    for tid, cols in ts_stats.items():
        cells = " | ".join(f"{cols[a_]['passes']}/{cols[a_]['n']}" for a_ in ARMS)
        lines.append(f"| `{tid}` | {role_lookup.get(tid,'')} | {cells} |")

    lines += ["", "## Honest read", "",
              "- ASA reflects whether GLM-5.2's typed operations, when APPLIED to a frozen "
              "snapshot, reproduce the gold end-state — not keyword overlap.",
              "- If arms are close under equal_access, that is the EXPECTED and correct pilot "
              "finding: the large v0.2/v0.4 gaps were artifacts of injected advantage, which "
              "this design removes.",
              "- A native win here would be meaningful ONLY if the null control shows no gap "
              "and the competitor-should-win control behaves as designed.",
              "- Sample is tiny: treat all numbers as descriptive. Confirmatory claims require "
              "the full v0.6 build (production-executor oracle, both access regimes, power-sized "
              "n, GLMM + Bayesian, pre-registration).",
              ]
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
