"""
LedgerBench v0.6 — REAL-TOOLS native-arm runner (difficulty ladder).

Runs a ladder of natural-language financial questions (simple -> comprehensive)
through the *real* production agent runtime (`GraphRuntimeService.invoke`)
against the seeded demo ledger, using the *real* tool registry
(`create_tool_registry`). NO custom benchmark tools — the model only ever sees
the tools the product actually exposes, executed against PostgreSQL.

Per question we record: answer, token usage (in/out/reasoning), every real tool
call (name + args), tool-call count, wall-clock latency. Output: JSONL + a
markdown summary + a compact table printed at the END (tail-safe).

Usage:
    python -m benchmarks.ledgerbench.v0_6_spec.real_tools.run_real
    python -m benchmarks.ledgerbench.v0_6_spec.real_tools.run_real --k 2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROVIDER = "glm"
OUT_DIR = Path(__file__).resolve().parent / "results"


def _json_default(o: Any) -> Any:
    from collections.abc import Mapping

    if isinstance(o, Mapping):
        return dict(o)
    if isinstance(o, (tuple, set, frozenset)):
        return list(o)
    return str(o)


@dataclass(frozen=True)
class Question:
    qid: str
    difficulty: str
    text: str
    expected_signal: str  # which real tools we'd expect to fire (not graded, just a note)


# Difficulty ladder: easy -> comprehensive. All answerable from the seeded
# demo ledger (HK young-professional, 627 txns, 2025-11 .. 2026-05).
LADDER: tuple[Question, ...] = (
    Question(
        qid="L1_dining_total",
        difficulty="easy",
        text="我最近三个月在餐饮（Dining）上一共花了多少？",
        expected_signal="quant_get_expenses(categories=[Dining])",
    ),
    Question(
        qid="L2_cashflow",
        difficulty="medium",
        text="我最近几个月的现金流怎么样？每月大概能结余多少？",
        expected_signal="quant_get_cashflow",
    ),
    Question(
        qid="L3_budget_diag",
        difficulty="medium-hard",
        text="我的预算执行情况如何？有哪些类别在超支，需要我注意？",
        expected_signal="quant_get_budget_diagnostics",
    ),
    Question(
        qid="L4_full_analysis",
        difficulty="hard",
        text="请给我的整体财务状况做一次全面、深入的分析：净资产结构、现金流健康度、"
        "支出风险、应急储备是否充足，以及最值得优先改进的地方。",
        expected_signal="quant_deep_scan + multiple reads (open-ended)",
    ),
)


async def main(k: int) -> None:
    # langgraph package must finish initializing before turn_context is touched
    # (see probe.py for the cycle explanation).
    import vestry.orchestrator.langgraph  # noqa: F401

    from scripts.seed_demo_daily_life import ensure_user
    from vestry.ledger.db import initialize_ledger_engine
    from vestry.presentation.dependencies.providers import get_graph_runtime_service
    from vestry.runtime.contracts import RunCompletedEvent, ToolCallEvent
    from vestry.runtime.turn_context import RuntimeTurnContext

    await initialize_ledger_engine()
    demo_user_id = await ensure_user()
    runtime = get_graph_runtime_service()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    jsonl_path = OUT_DIR / f"real_tools_run_{stamp}.jsonl"
    rows: list[dict[str, Any]] = []

    with jsonl_path.open("w", encoding="utf-8") as fh:
        for q in LADDER:
            for rep in range(k):
                turn = RuntimeTurnContext.from_chat_stream(
                    run_id=f"{q.qid}-{rep}-{uuid.uuid4().hex[:6]}",
                    query=q.text,
                    session_id=f"real-{q.qid}-{rep}-{uuid.uuid4().hex[:6]}",
                    provider=PROVIDER,
                    provider_model=None,
                    actor=demo_user_id,
                    user_id=demo_user_id,
                    surface="benchmark.real_tools.run",
                )
                # Use stream() not invoke(): ToolCallEvents are emitted via the
                # graph's *custom* stream mode and are NOT persisted into
                # state["events"], so invoke() (which returns only state events)
                # reports zero tool calls. stream() surfaces the custom events.
                t0 = time.perf_counter()
                streamed: list[Any] = []
                result = None
                with turn.install_runtime_scopes(memory_service=None):
                    async for update in runtime.stream(turn.to_graph_request()):
                        streamed.extend(update.events)
                        if update.result is not None:
                            result = update.result
                latency_s = time.perf_counter() - t0

                tool_calls = [e for e in streamed if isinstance(e, ToolCallEvent)]
                completed = any(
                    isinstance(e, RunCompletedEvent) for e in streamed
                )
                output = getattr(result, "output", None)
                usage = getattr(output, "usage", None)
                in_tok = getattr(usage, "input_tokens", None) if usage else None
                out_tok = getattr(usage, "output_tokens", None) if usage else None
                reas_tok = (
                    getattr(usage, "reasoning_tokens", None) if usage else None
                )
                answer_text = ""
                if output is not None and getattr(output, "answer", None):
                    answer_text = getattr(output.answer, "text", "") or ""

                row = {
                    "qid": q.qid,
                    "difficulty": q.difficulty,
                    "rep": rep,
                    "query": q.text,
                    "expected_signal": q.expected_signal,
                    "tool_call_count": len(tool_calls),
                    "tool_names": [e.tool_name for e in tool_calls],
                    "tool_calls": [
                        {"name": e.tool_name, "arguments": e.arguments}
                        for e in tool_calls
                    ],
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "reasoning_tokens": reas_tok,
                    "total_tokens": (in_tok or 0) + (out_tok or 0),
                    "latency_s": round(latency_s, 2),
                    "n_events": len(streamed),
                    "completed": completed,
                    "answer_chars": len(answer_text),
                    "answer": answer_text,
                }
                rows.append(row)
                fh.write(json.dumps(row, ensure_ascii=False, default=_json_default) + "\n")
                fh.flush()
                print(
                    f"[done] {q.qid} rep{rep}: tools={len(tool_calls)} "
                    f"tok={row['total_tokens']} {latency_s:.1f}s",
                    flush=True,
                )

    _write_markdown(rows, stamp)
    _print_table(rows)
    print(f"\nartifacts: {jsonl_path}")


def _agg(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_q: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_q.setdefault(r["qid"], []).append(r)
    out: dict[str, dict[str, Any]] = {}
    for qid, rs in by_q.items():
        n = len(rs)
        out[qid] = {
            "difficulty": rs[0]["difficulty"],
            "query": rs[0]["query"],
            "tool_calls_mean": sum(r["tool_call_count"] for r in rs) / n,
            "tokens_mean": sum(r["total_tokens"] for r in rs) / n,
            "in_mean": sum((r["input_tokens"] or 0) for r in rs) / n,
            "out_mean": sum((r["output_tokens"] or 0) for r in rs) / n,
            "latency_mean": sum(r["latency_s"] for r in rs) / n,
            "tool_names": rs[0]["tool_names"],
            "completed_all": all(r["completed"] for r in rs),
        }
    return out


def _print_table(rows: list[dict[str, Any]]) -> None:
    agg = _agg(rows)
    print("\n" + "=" * 100)
    print("REAL-TOOLS NATIVE ARM — difficulty ladder (means over reps)")
    print("=" * 100)
    hdr = f"{'qid':<18}{'diff':<13}{'#tools':>7}{'in_tok':>9}{'out_tok':>9}{'total':>9}{'lat_s':>8}"
    print(hdr)
    print("-" * 100)
    for qid in [q.qid for q in LADDER]:
        a = agg.get(qid)
        if not a:
            continue
        print(
            f"{qid:<18}{a['difficulty']:<13}{a['tool_calls_mean']:>7.1f}"
            f"{a['in_mean']:>9.0f}{a['out_mean']:>9.0f}{a['tokens_mean']:>9.0f}"
            f"{a['latency_mean']:>8.1f}"
        )
    print("-" * 100)
    for qid in [q.qid for q in LADDER]:
        a = agg.get(qid)
        if not a:
            continue
        print(f"  {qid}: {a['tool_names']}")
    print("=" * 100)


def _write_markdown(rows: list[dict[str, Any]], stamp: str) -> None:
    agg = _agg(rows)
    lines = [
        f"# LedgerBench v0.6 — Real-Tools Native Arm ({stamp})",
        "",
        "Native arm = the **real** Vestry production pipeline "
        "(`GraphRuntimeService.invoke`) with the **real** tool registry "
        "(`create_tool_registry`), executed against the seeded PostgreSQL demo "
        "ledger (627 txns). No custom benchmark tools.",
        "",
        "| qid | difficulty | #tools (mean) | in_tok | out_tok | total_tok | latency_s | completed |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for q in LADDER:
        a = agg.get(q.qid)
        if not a:
            continue
        lines.append(
            f"| {q.qid} | {a['difficulty']} | {a['tool_calls_mean']:.1f} | "
            f"{a['in_mean']:.0f} | {a['out_mean']:.0f} | {a['tokens_mean']:.0f} | "
            f"{a['latency_mean']:.1f} | {'yes' if a['completed_all'] else 'NO'} |"
        )
    lines += ["", "## Tools actually invoked per question", ""]
    for q in LADDER:
        a = agg.get(q.qid)
        if not a:
            continue
        lines.append(f"- **{q.qid}** ({q.difficulty}): `{a['tool_names']}`")
    md_path = OUT_DIR / f"real_tools_report_{stamp}.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=1, help="repeats per question")
    args = ap.parse_args()
    asyncio.run(main(args.k))
