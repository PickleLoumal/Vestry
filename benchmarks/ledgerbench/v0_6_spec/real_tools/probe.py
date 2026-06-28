"""
LedgerBench v0.6 — REAL-TOOLS probe.

Runs ONE natural-language query through the *real* production agent runtime
(`GraphRuntimeService.invoke`) against the seeded demo ledger, using the *real*
tool registry (`create_tool_registry`) — NO custom benchmark tools.

Captures, per run:
  - final answer text
  - token usage (input / output / reasoning) from result.output.usage
  - every real tool call (name + arguments) from result.events (ToolCallEvent)

This is the control-variable-correct native arm: the model only ever sees the
tools the product actually exposes, and executes them against PostgreSQL.

Usage:
    python -m benchmarks.ledgerbench.v0_6_spec.real_tools.probe "我的净资产和各账户余额是多少？"
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from typing import Any

PROVIDER = "glm"


async def run_query(query: str, *, provider: str = PROVIDER) -> dict[str, Any]:
    # Load the langgraph package FIRST (from the graph side) so its __init__
    # completes before anything imports turn_context. turn_context needs the
    # leaf module langgraph.types, but importing that runs langgraph/__init__
    # which eagerly loads graph (which needs turn_context) — a cycle that only
    # deadlocks when turn_context is touched before the package is initialized.
    import vestry.orchestrator.langgraph  # noqa: F401

    from vestry.presentation.dependencies.providers import get_graph_runtime_service
    from vestry.ledger.db import initialize_ledger_engine
    from vestry.runtime.contracts import RunCompletedEvent, ToolCallEvent
    from vestry.runtime.turn_context import RuntimeTurnContext

    from scripts.seed_demo_daily_life import ensure_user

    await initialize_ledger_engine()
    demo_user_id = await ensure_user()

    turn = RuntimeTurnContext.from_chat_stream(
        run_id=f"probe-{uuid.uuid4().hex[:8]}",
        query=query,
        session_id=f"probe-session-{uuid.uuid4().hex[:8]}",
        provider=provider,
        provider_model=None,
        actor=demo_user_id,
        user_id=demo_user_id,
        surface="benchmark.real_tools.probe",
    )

    runtime = get_graph_runtime_service()

    with turn.install_runtime_scopes(memory_service=None):
        result = await runtime.invoke(turn.to_graph_request())

    tool_calls = [e for e in result.events if isinstance(e, ToolCallEvent)]
    completed = next(
        (e for e in result.events if isinstance(e, RunCompletedEvent)), None
    )

    output = result.output
    usage = getattr(output, "usage", None)
    answer_text = ""
    if output is not None and getattr(output, "answer", None) is not None:
        answer_text = getattr(output.answer, "text", "") or ""

    return {
        "query": query,
        "provider": provider,
        "answer": answer_text,
        "usage": {
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "reasoning_tokens": getattr(usage, "reasoning_tokens", None),
        }
        if usage is not None
        else None,
        "tool_calls": [
            {"name": e.tool_name, "arguments": e.arguments} for e in tool_calls
        ],
        "tool_call_count": len(tool_calls),
        "tool_names": [e.tool_name for e in tool_calls],
        "has_completed_event": completed is not None,
        "n_events": len(result.events),
    }


def _print_report(r: dict[str, Any]) -> None:
    print("=" * 78)
    print(f"QUERY    : {r['query']}")
    print(f"PROVIDER : {r['provider']}")
    print("-" * 78)
    print(f"TOOL CALLS ({r['tool_call_count']}): {r['tool_names']}")
    for i, tc in enumerate(r["tool_calls"], 1):
        args = json.dumps(tc["arguments"], ensure_ascii=False)
        if len(args) > 160:
            args = args[:160] + "…"
        print(f"  {i:>2}. {tc['name']}  {args}")
    print("-" * 78)
    u = r["usage"]
    if u:
        total = (u["input_tokens"] or 0) + (u["output_tokens"] or 0)
        print(
            f"TOKENS   : in={u['input_tokens']} out={u['output_tokens']} "
            f"reasoning={u['reasoning_tokens']} total={total}"
        )
    else:
        print("TOKENS   : <none captured>")
    print(f"EVENTS   : {r['n_events']}  completed_event={r['has_completed_event']}")
    print("-" * 78)
    print("ANSWER:")
    print(r["answer"][:1200])
    print("=" * 78)


async def _main() -> None:
    query = (
        sys.argv[1]
        if len(sys.argv) > 1
        else "我现在的净资产和各账户余额是多少？最近的支出情况如何？"
    )
    r = await run_query(query)
    _print_report(r)


if __name__ == "__main__":
    asyncio.run(_main())
