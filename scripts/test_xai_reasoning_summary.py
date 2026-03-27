"""
Standalone test: does xAI return reasoning summary in the Responses API?

Tests three scenarios:
  1. Non-streaming response → inspect output for type:"reasoning" + summary
  2. Streaming response → log every SSE event type + check for reasoning_summary_text.delta
  3. Streaming with reasoning.summary parameter → same as 2 but with explicit summary request

Run:
    python scripts/test_xai_reasoning_summary.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

# Load .env.local
_ENV_PATH = Path(__file__).resolve().parent.parent / "config" / ".env.local"
if _ENV_PATH.exists():
    for line in _ENV_PATH.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())

API_KEY = os.environ.get("XAI_API_KEY") or os.environ.get("GROK_LLM_API_KEY", "")
BASE_URL = "https://api.x.ai/v1"
MODEL = os.environ.get("XAI_REASONING_MODEL", "grok-4.20-reasoning")

if not API_KEY:
    print("ERROR: XAI_API_KEY not found in env or config/.env.local")
    sys.exit(1)

MODELS_TO_TEST = [
    MODEL,
    "grok-4-0709",
    "grok-3-mini",
]

SIMPLE_INPUT = [
    {"role": "user", "content": "What is 17 * 23? Think step by step."},
]

HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_KEY}",
}

DIVIDER = "=" * 72


async def test_non_streaming(model: str = MODEL) -> None:
    """Test 1: non-streaming — inspect full response JSON for reasoning summary."""
    print(f"\n{DIVIDER}")
    print(f"TEST: Non-streaming — model={model}")
    print(DIVIDER)

    body: dict = {
        "model": model,
        "input": SIMPLE_INPUT,
        "stream": False,
        "include": ["reasoning.encrypted_content"],
    }
    if model in ("grok-3-mini",):
        body["reasoning"] = {"effort": "high"}

    async with httpx.AsyncClient(base_url=BASE_URL, headers=HEADERS, timeout=120) as client:
        resp = await client.post("/responses", content=json.dumps(body))
        resp.raise_for_status()
        data = resp.json()

    print(f"\nModel: {data.get('model')}")
    print(f"Status: {data.get('status')}")

    usage = data.get("usage") or {}
    details = usage.get("output_tokens_details") or usage.get("completion_tokens_details") or {}
    print(f"Reasoning tokens: {details.get('reasoning_tokens', 'N/A')}")
    print(f"Output tokens: {usage.get('output_tokens', usage.get('completion_tokens', 'N/A'))}")

    reasoning_param = data.get("reasoning")
    print(f"\nTop-level 'reasoning' field: {json.dumps(reasoning_param, indent=2)}")

    output = data.get("output") or []
    print(f"\nOutput items ({len(output)}):")
    for i, item in enumerate(output):
        item_type = item.get("type", "?")
        print(f"\n  [{i}] type={item_type}")
        if item_type == "reasoning":
            summary = item.get("summary") or []
            encrypted = item.get("encrypted_content")
            print(f"      summary entries: {len(summary)}")
            for j, entry in enumerate(summary):
                entry_type = entry.get("type", "?")
                text = entry.get("text", "")
                preview = text[:300] + "..." if len(text) > 300 else text
                print(f"        [{j}] type={entry_type}")
                print(f"            text: {preview}")
            if encrypted:
                print(f"      encrypted_content: {str(encrypted)[:80]}...")
            else:
                print(f"      encrypted_content: (none)")
        elif item_type == "message":
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    print(f"      text: {part.get('text', '')[:200]}")


async def test_streaming(*, with_summary_param: bool = False) -> None:
    """Test 2/3: streaming — log every SSE event type."""
    label = "with reasoning.summary=detailed" if with_summary_param else "default"
    test_num = 3 if with_summary_param else 2
    print(f"\n{DIVIDER}")
    print(f"TEST {test_num}: Streaming response ({label})")
    print(DIVIDER)

    body: dict = {
        "model": MODEL,
        "input": SIMPLE_INPUT,
        "stream": True,
        "include": ["reasoning.encrypted_content"],
    }
    if with_summary_param:
        body["reasoning"] = {"summary": "detailed"}

    event_counts: dict[str, int] = {}
    reasoning_delta_texts: list[str] = []
    completed_response: dict | None = None

    async with httpx.AsyncClient(base_url=BASE_URL, headers=HEADERS, timeout=120) as client:
        async with client.stream("POST", "/responses", content=json.dumps(body)) as resp:
            resp.raise_for_status()
            buffer = ""
            async for chunk in resp.aiter_text():
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:]
                    if payload == "[DONE]":
                        continue
                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        continue

                    evt = data.get("type", "unknown")
                    event_counts[evt] = event_counts.get(evt, 0) + 1

                    if evt in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
                        delta = data.get("delta", "")
                        if delta:
                            reasoning_delta_texts.append(delta)

                    if evt == "response.output_item.added":
                        item = data.get("item") or {}
                        if item.get("type") == "reasoning":
                            print(f"  >> output_item.added: reasoning item detected")

                    if evt == "response.output_item.done":
                        item = data.get("item") or {}
                        if item.get("type") == "reasoning":
                            summary = item.get("summary") or []
                            print(f"  >> output_item.done: reasoning item, summary entries={len(summary)}")
                            for j, entry in enumerate(summary):
                                text = entry.get("text", "")
                                preview = text[:200] + "..." if len(text) > 200 else text
                                print(f"       [{j}] type={entry.get('type')} text={preview}")

                    if evt == "response.completed":
                        completed_response = data.get("response") or {}

    print(f"\nSSE event type counts:")
    for evt_type, count in sorted(event_counts.items()):
        marker = " <<<" if "reasoning" in evt_type.lower() else ""
        print(f"  {evt_type}: {count}{marker}")

    if reasoning_delta_texts:
        full = "".join(reasoning_delta_texts)
        print(f"\nStreaming reasoning delta text ({len(full)} chars):")
        print(f"  {full[:500]}{'...' if len(full) > 500 else ''}")
    else:
        print(f"\nNo streaming reasoning delta events received.")

    if completed_response:
        output = completed_response.get("output") or []
        reasoning_items = [item for item in output if isinstance(item, dict) and item.get("type") == "reasoning"]
        print(f"\nCompleted response reasoning items: {len(reasoning_items)}")
        for i, item in enumerate(reasoning_items):
            summary = item.get("summary") or []
            encrypted = item.get("encrypted_content")
            print(f"  [{i}] summary entries={len(summary)}, has_encrypted={'yes' if encrypted else 'no'}")
            for j, entry in enumerate(summary):
                text = entry.get("text", "")
                preview = text[:300] + "..." if len(text) > 300 else text
                print(f"    [{j}] type={entry.get('type')}")
                print(f"        text: {preview}")


async def main() -> None:
    print(f"xAI Reasoning Summary Test")
    print(f"Default model: {MODEL}")
    print(f"API Key: {API_KEY[:12]}...{API_KEY[-4:]}")

    for m in MODELS_TO_TEST:
        try:
            await test_non_streaming(model=m)
        except Exception as e:
            print(f"  ERROR: {e}")

    print(f"\n{DIVIDER}")
    print("DONE")
    print(DIVIDER)


if __name__ == "__main__":
    asyncio.run(main())
