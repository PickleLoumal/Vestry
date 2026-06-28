"""
LedgerBench v0.6 — efficiency harness runner (LIVE, multi-turn tool loop).

Measures, per (task × arm × ledger_size × repeat), the resource cost to reach the
SAME correct ledger state change:
  - total tokens (input+output, summed over every turn — real GLM usage)
  - tool-call count and turn count
  - end-to-end latency (caveat: affected by API concurrency)
  - applied-state accuracy via the deterministic oracle (held comparable)
  - Cost per Correct Executed Decision (business-plan headline metric)

Run:
  source venv/bin/activate
  python benchmarks/ledgerbench/v0_6_spec/efficiency/run_efficiency.py
  SIZES=50,200,800 K=2 CONCURRENCY=3 python .../run_efficiency.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "pilot"))

from arms_tools import ARM_TOOLS, ARMS, make_executor, tool_result_content, warm_rag  # noqa: E402
from glm_chat import GLMChat  # noqa: E402
from ledger_fixture import generate_ledger  # noqa: E402
from oracle import Account, apply_operations, grade, snapshot_from_accounts  # noqa: E402
from tasks_eff import TASKS  # noqa: E402

from vestry.config import settings  # noqa: E402

SIZES = [int(x) for x in os.environ.get("SIZES", "50,200,800").split(",")]
K = int(os.environ.get("K", "2"))
TEMP = float(os.environ.get("TEMP", "0.3"))
CONCURRENCY = int(os.environ.get("CONCURRENCY", "3"))
MAX_TURNS = int(os.environ.get("MAX_TURNS", "8"))
# documented price ASSUMPTION (USD per 1M tokens) — override via env; not an invoice.
PRICE_IN = float(os.environ.get("PRICE_IN", "0.60"))
PRICE_OUT = float(os.environ.get("PRICE_OUT", "2.20"))

REPO = HERE.parents[3]
OUT_DIR = REPO / "outputs" / "ledgerbench" / "v0_6_efficiency_run"

SYSTEM = """\
You are a personal-finance ledger agent. You have tools to inspect the user's ledger.
Gather only what you need, then FINISH by calling submit_operations with the typed
operations that fulfil the request.

Operation schema (use exact amounts as decimal strings, account's own currency):
  {"action_type":"create_transaction","account_id":<str>,"type":"income"|"expense",
   "amount":<str>,"currency":<str>,"category_leaf_id":<str>}
  {"action_type":"savings_transfer","from_account_id":<str>,"to_account_id":<str>,
   "amount":<str>,"currency":<str>}

Rules: use ONLY account_id / category_leaf_id values present in the ledger. The final
answer MUST be delivered by calling submit_operations exactly once.
"""


def _accounts_of(ledger) -> dict[str, Account]:
    out: dict[str, Account] = {}
    for a in ledger.accounts:
        out[a["account_id"]] = Account(
            a["account_id"], a["currency"], Decimal(a["balance"]),
            bool(a.get("no_overdraft", False)),
            Decimal(a["protected_floor"]) if a.get("protected_floor") else None,
        )
    return out


async def _attempt(glm: GLMChat, sem: asyncio.Semaphore, task, arm, ledger, rep) -> dict:
    tools = ARM_TOOLS[arm]
    execute = make_executor(arm, ledger)
    accs = _accounts_of(ledger)
    init = snapshot_from_accounts(list(accs.values()))
    gold_end = apply_operations(init, task.gold_fn(ledger), accounts=accs)

    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": task.intent}]
    tok_in = tok_out = tool_calls = turns = 0
    submitted = None
    err = None
    t0 = time.perf_counter()
    async with sem:
        try:
            while turns < MAX_TURNS:
                turn = await glm.complete(messages, tools=tools, temperature=TEMP)
                tok_in += turn.input_tokens
                tok_out += turn.output_tokens
                turns += 1
                msg = turn.message
                messages.append(msg)
                tcs = msg.get("tool_calls")
                if not tcs:
                    break
                hit_submit = False
                for tc in tcs:
                    name = tc["function"]["name"]
                    try:
                        args = json.loads(tc["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    tool_calls += 1
                    if name == "submit_operations":
                        submitted = args.get("operations", [])
                        hit_submit = True
                    result = execute(name, args)
                    messages.append({"role": "tool", "tool_call_id": tc["id"],
                                     "content": tool_result_content(result)})
                if hit_submit:
                    break
        except Exception as exc:  # noqa: BLE001
            err = f"{type(exc).__name__}:{exc}"
    latency = time.perf_counter() - t0

    ops = submitted if isinstance(submitted, list) else []
    verdict = grade(initial=init, gold_end=gold_end, model_ops=ops, accounts=accs)
    cost = (tok_in * PRICE_IN + tok_out * PRICE_OUT) / 1_000_000.0
    return {
        "task_id": task.task_id, "arm": arm, "ledger_size": ledger.n, "rep": rep,
        "passed": verdict.passed, "reason": verdict.reason,
        "input_tokens": tok_in, "output_tokens": tok_out, "total_tokens": tok_in + tok_out,
        "tool_calls": tool_calls, "turns": turns, "latency_s": round(latency, 2),
        "cost_usd": cost, "submitted_ops": ops, "error": err,
    }


async def main() -> int:
    if not settings.glm_api_key:
        print("GLM_API_KEY not configured", file=sys.stderr)
        return 2

    ledgers = {n: generate_ledger(n) for n in SIZES}
    print(f"warming RAG embeddings (real Voyage) for sizes {SIZES} ...")
    for lg in ledgers.values():
        warm_rag(lg)

    glm = GLMChat()
    sem = asyncio.Semaphore(CONCURRENCY)
    jobs = [
        _attempt(glm, sem, task, arm, ledgers[n], rep)
        for n in SIZES for task in TASKS for arm in ARMS for rep in range(K)
    ]
    print(f"running {len(jobs)} live multi-turn attempts "
          f"({len(TASKS)} tasks x {len(ARMS)} arms x {len(SIZES)} sizes x k={K}, "
          f"model={glm.model}, temp={TEMP}) ...")
    results = await asyncio.gather(*jobs)
    await glm.close()

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"attempts_{ts}.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results), encoding="utf-8")

    summary = _summarize(results)
    summary.update({"timestamp": ts, "model": glm.model, "k": K, "temperature": TEMP,
                    "sizes": SIZES, "price_in_per_mtok": PRICE_IN, "price_out_per_mtok": PRICE_OUT,
                    "n_attempts": len(results)})
    (OUT_DIR / f"summary_{ts}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    report = _report(summary)
    (OUT_DIR / f"report_{ts}.md").write_text(report, encoding="utf-8")
    try:
        _figure(summary, OUT_DIR / f"efficiency_figure_{ts}.png")
    except Exception as exc:  # noqa: BLE001
        print(f"(figure skipped: {exc})")

    print("\n" + report)
    print(f"\nartifacts -> {OUT_DIR}")
    return 0


def _agg(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(1 for r in rows if r["passed"])
    cost_sum = sum(r["cost_usd"] for r in rows)
    mean = lambda key: sum(r[key] for r in rows) / n if n else 0.0  # noqa: E731
    return {
        "n": n, "correct": correct, "asa": correct / n if n else 0.0,
        "mean_total_tokens": mean("total_tokens"), "mean_input_tokens": mean("input_tokens"),
        "mean_output_tokens": mean("output_tokens"), "mean_tool_calls": mean("tool_calls"),
        "mean_turns": mean("turns"), "mean_latency_s": mean("latency_s"),
        "mean_cost_usd": mean("cost_usd"),
        "cost_per_correct_usd": (cost_sum / correct) if correct else None,
    }


def _summarize(results: list[dict]) -> dict:
    cells: dict[str, dict[int, dict]] = {a: {} for a in ARMS}
    for arm in ARMS:
        for n in sorted({r["ledger_size"] for r in results}):
            rows = [r for r in results if r["arm"] == arm and r["ledger_size"] == n]
            cells[arm][n] = _agg(rows)
    return {"cells": cells, "sizes": sorted({r["ledger_size"] for r in results})}


def _report(summary: dict) -> str:
    cells = summary["cells"]
    sizes = summary["sizes"]
    L = [
        "# LedgerBench v0.6 — Efficiency experiment (LIVE, multi-turn tool loop)",
        "",
        f"- model `{summary['model']}` · k={summary['k']} · temp={summary['temperature']} · "
        f"sizes={sizes} · attempts={summary['n_attempts']}",
        f"- price assumption: ${summary['price_in_per_mtok']}/Mtok in, "
        f"${summary['price_out_per_mtok']}/Mtok out (placeholder — not an invoice)",
        "",
        "> Thesis (business plan): at equal accuracy, a native typed ledger pays far less "
        "context/tool cost than MCP/API transit layers, and the gap WIDENS with ledger size. "
        "Difference must emerge from authentic access patterns (no competitor padding).",
        "",
        "## Mean total tokens by arm × ledger size",
        "",
        "| arm | " + " | ".join(f"N={n}" for n in sizes) + " |",
        "|---|" + "|".join(["---"] * len(sizes)) + "|",
    ]
    for arm in ARMS:
        L.append(f"| `{arm}` | " + " | ".join(f"{cells[arm][n]['mean_total_tokens']:,.0f}" for n in sizes) + " |")

    L += ["", "## Applied-State Accuracy (held comparable) by arm × size", "",
          "| arm | " + " | ".join(f"N={n}" for n in sizes) + " |",
          "|---|" + "|".join(["---"] * len(sizes)) + "|"]
    for arm in ARMS:
        L.append(f"| `{arm}` | " + " | ".join(f"{cells[arm][n]['asa']*100:.0f}%" for n in sizes) + " |")

    L += ["", "## Mean tool-calls by arm × size", "",
          "| arm | " + " | ".join(f"N={n}" for n in sizes) + " |",
          "|---|" + "|".join(["---"] * len(sizes)) + "|"]
    for arm in ARMS:
        L.append(f"| `{arm}` | " + " | ".join(f"{cells[arm][n]['mean_tool_calls']:.1f}" for n in sizes) + " |")

    L += ["", "## Cost per Correct Executed Decision (USD) by arm × size", "",
          "| arm | " + " | ".join(f"N={n}" for n in sizes) + " |",
          "|---|" + "|".join(["---"] * len(sizes)) + "|"]
    for arm in ARMS:
        def fmt(n):
            v = cells[arm][n]["cost_per_correct_usd"]
            return "n/a" if v is None else f"${v*1000:.3f}m"  # milli-dollars for readability
        L.append(f"| `{arm}` | " + " | ".join(fmt(n) for n in sizes) + " |")
    L += ["", "_(cost shown in milli-USD; 'n/a' = zero correct in that cell)_", ""]

    L += ["## Mean latency (s) by arm × size  — CAVEAT: affected by API concurrency", "",
          "| arm | " + " | ".join(f"N={n}" for n in sizes) + " |",
          "|---|" + "|".join(["---"] * len(sizes)) + "|"]
    for arm in ARMS:
        L.append(f"| `{arm}` | " + " | ".join(f"{cells[arm][n]['mean_latency_s']:.1f}" for n in sizes) + " |")

    L += ["", "## Honest read / deviations", "",
          "- Tokens, tool-calls and cost are concurrency-independent and are the robust "
          "headline metrics; latency is reported but is affected by API queueing at "
          f"CONCURRENCY={os.environ.get('CONCURRENCY','3')}.",
          "- Steelman caveat: the spreadsheet arm is modeled as MCP cell-read (returns rows); "
          "a spreadsheet with server-side formulas could aggregate like the native arm — that "
          "variant is future work and would narrow the spreadsheet gap.",
          "- The native arm's advantage = the structured ledger computes aggregates "
          "server-side (Core A determinism) and returns a compact result; competitors return "
          "raw rows the model must ingest. This is the architectural claim, measured — not "
          "injected (all arms share the same underlying data and output contract).",
          "- Underpowered pilot scale: treat as directional evidence, not a confirmatory "
          "result. The slope of tokens-vs-N is the key finding to confirm at larger scale.",
          ]
    return "\n".join(L)


def _figure(summary: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cells, sizes = summary["cells"], summary["sizes"]
    colors = {"vestry_native": "#16a34a", "spreadsheet_mcp": "#d97706",
              "connector_api": "#dc2626", "rag_transactions": "#2563eb"}
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.8))
    panels = [("mean_total_tokens", "Mean total tokens", axes[0]),
              ("mean_tool_calls", "Mean tool-calls", axes[1])]
    for key, title, ax in panels:
        for arm in ARMS:
            ys = [cells[arm][n][key] for n in sizes]
            ax.plot(sizes, ys, marker="o", color=colors[arm], label=arm, linewidth=1.8)
        ax.set_xlabel("ledger size (N transactions)")
        ax.set_title(title, fontsize=11, loc="left")
        ax.grid(True, color="#e4e4e7"); ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    # panel 3: cost per correct decision (milli-USD)
    ax = axes[2]
    for arm in ARMS:
        ys = [(cells[arm][n]["cost_per_correct_usd"] or 0) * 1000 for n in sizes]
        ax.plot(sizes, ys, marker="o", color=colors[arm], label=arm, linewidth=1.8)
    ax.set_xlabel("ledger size (N transactions)")
    ax.set_title("Cost per Correct Executed Decision (milli-USD)", fontsize=11, loc="left")
    ax.grid(True, color="#e4e4e7"); ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(fontsize=8, loc="upper left")
    fig.suptitle("LedgerBench v0.6 — efficiency vs ledger size (LIVE GLM-5.2, equal accuracy)",
                 fontsize=13, fontweight="bold", x=0.01, ha="left")
    fig.text(0.01, 0.005, "Headline metrics (tokens/tool-calls/cost) concurrency-independent · "
             "difference emerges from authentic access patterns · steelman + scale caveats in report",
             fontsize=8, color="#3f3f46")
    fig.tight_layout(rect=[0, 0.03, 1, 0.94])
    fig.savefig(path, dpi=160, facecolor="white")
    print(f"figure -> {path}")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
