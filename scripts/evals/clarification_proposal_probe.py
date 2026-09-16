# ruff: noqa: RUF001
"""Real-provider action-choice probe with no ledger writes.

Run from the repo root with the venv active:
python -m scripts.evals.clarification_proposal_probe --provider glm --ablate-protocol
The provider sees synthetic account/category data. Production input schemas,
clarification handler, permission resume and ModelToolLoop are exercised; only
proposal persistence is replaced by a recording handler. No API keys are printed.
"""

import argparse
import asyncio
import json
import traceback

from tests.test_action_continuation import action_tools
from tests.test_model_tool_loop import _tool_snapshot
from vestry.config import settings
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
from vestry.orchestrator.ask_user_question import ask_user_question_handler
from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
from vestry.runtime.loop.model_loop import (
    LoopProgressPolicy,
    ModelToolLoop,
    RuntimeTextDelta,
    RuntimeToolPermissionRequest,
)


async def main(args):
    proposals = []

    async def clarify(arguments):
        result = await ask_user_question_handler(arguments)
        if args.ablate_protocol:
            result.pop("instruction", None)
            result["summary"] = "Processing User's answer"
        return result

    definitions = action_tools(proposals, clarification_handler=clarify)
    permissions = InMemoryToolPermissionStore()
    query = (
        "请记两笔昨天的支出，都用 Pluse CNY，都是 Daily Expenses："
        "和gyx晚餐190元（社交还是餐饮我还没决定，你问我选）；深圳午餐184元归餐饮。"
    )
    prompt = build_unified_system_prompt(
        account_schema=[
            "Date: 2026-09-13. Currency: CNY.",
            "Account: Pluse CNY, id 00000000-0000-4000-8000-000000000001, CNY.",
            "Expense categories: 社交 id 00000000-0000-4000-8000-000000000002; "
            "餐饮 id 00000000-0000-4000-8000-000000000003.",
        ]
    )
    if args.ablate_protocol:
        prompt = prompt.replace(
            "A proposal is a draft awaiting ledger approval. Report it prepared "
            "only when the matching tool result confirms creation; report it "
            "recorded only when approval or posting succeeded. ",
            "",
        )
    client = (
        GLMResponsesClient(timeout=90)
        if args.provider == "glm"
        else XAIResponsesClient(timeout=90)
    )
    model = settings.glm_model if args.provider == "glm" else settings.grok_model
    results = {
        "provider": args.provider,
        "model": model,
        "ablate_protocol": args.ablate_protocol,
        "ledger_writes": 0,
        "clarifications": 0,
        "final": [],
    }
    try:
        async with asyncio.timeout(150):
            async for event in ModelToolLoop(
                client=client,
                tool_registry=_tool_snapshot(
                    {d.name: d.handler for d in definitions},
                    tool_defs=definitions,
                    request=build_vestry_loop_tool_pool_request(
                        provider=args.provider, model=model
                    ),
                ),
                tool_permission_store=permissions,
                progress_policy=LoopProgressPolicy(max_provider_turns=6),
            ).run(
                model=model,
                instructions=prompt,
                input=[{"role": "user", "content": query}],
                metadata={
                    "provider": args.provider,
                    "actor": "probe",
                    "session_id": "probe",
                    "run_id": "probe",
                    "original_query": query,
                },
            ):
                if isinstance(event, RuntimeToolPermissionRequest):
                    results["clarifications"] += 1
                    permissions.resolve(
                        session_id="probe",
                        actor="probe",
                        call_id=event.call_id,
                        approved=True,
                        answers={
                            q["question_id"]: "社交"
                            for q in event.arguments["questions"]
                        },
                    )
                if isinstance(event, RuntimeTextDelta):
                    results["final"].append(event.text)
    except Exception as exc:
        results["error_type"] = type(exc).__name__
        if isinstance(exc, RuntimeError) and str(exc).startswith("xAI API error"):
            diagnostic = str(exc)
            for secret in (settings.xai_api_key, settings.grok_api_key):
                if secret:
                    diagnostic = diagnostic.replace(secret, "[credential]")
            results["provider_error"] = diagnostic
        results["error_at"] = [
            {"file": frame.filename, "line": frame.lineno, "function": frame.name}
            for frame in traceback.extract_tb(exc.__traceback__)
        ]
        # Do not print raw transport errors, URLs, or provider diagnostics.
    finally:
        results["proposals"] = proposals
        rows = proposals[0].get("items", []) if len(proposals) == 1 else []
        results["passed"] = (
            results.get("error_type") is None
            and results["clarifications"] == 1
            and len(rows) == 2
            and {row.get("amount") for row in rows} == {190, 184}
            and all(
                row.get("type") == "expense"
                and row.get("currency", "CNY") == "CNY"
                and row.get("date") == "2026-09-12"
                and row.get("source_account_id")
                == "00000000-0000-4000-8000-000000000001"
                and row.get("tags") == ["Daily Expenses"]
                and row.get("category_id")
                == (
                    "00000000-0000-4000-8000-000000000002"
                    if row.get("amount") == 190
                    else "00000000-0000-4000-8000-000000000003"
                )
                for row in rows
            )
            and results["final"] == ["[proposal:dry-run-proposal]"]
        )
        print("PROBE_RESULT " + json.dumps(results, ensure_ascii=False), flush=True)
        close = getattr(client, "close", None)
        if close is not None:
            await close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["glm", "xai"], default="glm")
    parser.add_argument("--ablate-protocol", action="store_true")
    asyncio.run(main(parser.parse_args()))
