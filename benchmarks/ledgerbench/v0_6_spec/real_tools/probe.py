"""
LedgerBench v0.6 — REAL-TOOLS probe.

Runs ONE natural-language query through the production Vestry Loop
(`VestryLoop.invoke`) against the seeded demo ledger. The loop is built by the
production composition root, including the real tool registry — NO custom
benchmark tools.

Captures, per run:
  - final answer text
  - token usage (input / output / reasoning) from result.output.usage
  - every real tool call (name + arguments) from result.events (ToolCallEvent)

This is the control-variable-correct native arm: the model only ever sees the
tools the product actually exposes, and executes them against PostgreSQL.

Usage:
    python -m benchmarks.ledgerbench.v0_6_spec.real_tools.probe "..."
"""

# Chinese benchmark inputs intentionally use full-width punctuation.
# ruff: noqa: RUF001

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from typing import Any

PROVIDER = "glm"


async def run_query(query: str, *, provider: str = PROVIDER) -> dict[str, Any]:
    from scripts.seed_demo_daily_life import ensure_user
    from vestry.ledger.db import initialize_ledger_engine
    from vestry.presentation.dependencies.providers import (
        get_memory_service,
        get_vestry_loop,
    )
    from vestry.runtime.contracts import RunCompletedEvent, ToolCallEvent
    from vestry.runtime.loop.context import TurnContextSnapshot

    await initialize_ledger_engine()
    demo_user_id = await ensure_user()

    turn = TurnContextSnapshot.from_chat_stream(
        run_id=f"probe-{uuid.uuid4().hex[:8]}",
        query=query,
        session_id=f"probe-session-{uuid.uuid4().hex[:8]}",
        provider=provider,
        provider_model=None,
        actor=demo_user_id,
        user_id=demo_user_id,
        surface="benchmark.real_tools.probe",
    )
    request = turn.to_turn_request()

    loop = get_vestry_loop()

    with turn.install_runtime_scopes(memory_service=get_memory_service()):
        result = await loop.invoke(request)

    tool_calls = [e for e in result.events if isinstance(e, ToolCallEvent)]
    completed = next(
        (e for e in result.events if isinstance(e, RunCompletedEvent)), None
    )

    output = result.output
    usage = getattr(output, "usage", None)
    answer_text = output.document.plain_text if output is not None else ""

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
    parser = argparse.ArgumentParser(
        description="Run one query through the production Vestry Loop.",
    )
    parser.add_argument(
        "query",
        nargs="?",
        default="我现在的净资产和各账户余额是多少？最近的支出情况如何？",
    )
    parser.add_argument("--provider", default=PROVIDER)
    args = parser.parse_args()
    r = await run_query(args.query, provider=args.provider)
    _print_report(r)


if __name__ == "__main__":
    asyncio.run(_main())
