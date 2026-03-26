#!/usr/bin/env python3
"""
Probe Grok (xAI) for end-to-end visibility of "reasoning" / chain-of-thought style fields.

Uses the same env loading as the app (vestry.config.settings):
  - config/.env.local, config/.env, or .env
  - GROK_API_KEY / XAI_API_KEY (and aliases from Settings)

This script does NOT mutate ledger data. It only calls the xAI API.

Examples (from repo root):

  python scripts/test/grok_reasoning_probe.py --mode openai_stream
  python scripts/test/grok_reasoning_probe.py --mode openai_tools
  python scripts/test/grok_reasoning_probe.py --mode xai_sdk_stream
  python scripts/test/grok_reasoning_probe.py --mode xai_sdk_stream --verbose  # every chunk (huge)

Optional overrides:

  GROK_MODEL=grok-3 python scripts/test/grok_reasoning_probe.py --mode openai_stream

For CI / headless environments without keys, the script exits with code 2 and a clear message.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping
from typing import Any

# Repo root on sys.path when run as `python scripts/test/grok_reasoning_probe.py`
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


def _pick_api_key() -> str | None:
    from vestry.config import settings

    return (
        settings.grok_api_key
        or settings.xai_api_key
        or os.environ.get("GROK_API_KEY")
        or os.environ.get("XAI_API_KEY")
    )


def _pick_model(cli_model: str | None) -> str:
    if cli_model:
        return cli_model
    from vestry.config import settings

    return os.environ.get("GROK_MODEL") or settings.xai_model or settings.grok_model


def _pick_base_url() -> str:
    from vestry.config import settings

    return settings.grok_base_url.rstrip("/")


def _maybe_protobuf_to_dict(obj: Any) -> dict[str, Any] | None:
    """Serialize google.protobuf messages (xAI SDK uses these for usage/chunks)."""
    try:
        from google.protobuf.message import Message
        from google.protobuf.json_format import MessageToDict
    except ImportError:
        return None
    if isinstance(obj, Message):
        try:
            return MessageToDict(obj, preserving_proto_field_name=True)
        except Exception:
            return None
    return None


def _serialize_public(obj: Any, *, max_depth: int = 2) -> Any:
    """Best-effort JSON-serializable snapshot for logging."""
    if max_depth <= 0:
        return f"<{type(obj).__name__}>"

    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj

    proto_dict = _maybe_protobuf_to_dict(obj)
    if proto_dict is not None:
        return _serialize_public(proto_dict, max_depth=max_depth - 1)

    if isinstance(obj, Mapping):
        out: dict[str, Any] = {}
        for k, v in list(obj.items())[:80]:
            try:
                out[str(k)] = _serialize_public(v, max_depth=max_depth - 1)
            except Exception:
                out[str(k)] = f"<unserializable:{type(v).__name__}>"
        return out

    if isinstance(obj, (list, tuple)):
        return [_serialize_public(x, max_depth=max_depth - 1) for x in obj[:40]]

    model_dump = getattr(obj, "model_dump", None)
    if callable(model_dump):
        try:
            return _serialize_public(model_dump(mode="python"), max_depth=max_depth - 1)
        except Exception:
            pass

    dict_fn = getattr(obj, "dict", None)
    if callable(dict_fn):
        try:
            return _serialize_public(dict_fn(), max_depth=max_depth - 1)
        except Exception:
            pass

    if hasattr(obj, "__dict__"):
        raw = {
            k: v
            for k, v in vars(obj).items()
            if not k.startswith("_") and v is not None
        }
        trimmed = {k: v for k, v in list(raw.items())[:60]}
        return _serialize_public(trimmed, max_depth=max_depth - 1)

    return str(obj)[:500]


# Prefer explicit attrs over dir(delta) — avoids Pydantic v2 deprecation noise on Chat Completion deltas.
_DELTA_ATTRS = (
    "content",
    "role",
    "refusal",
    "tool_calls",
    "function_call",
    "reasoning_content",
    "reasoning",
    "reasoning_delta",
)


def _delta_interesting_keys(delta: Any) -> dict[str, Any]:
    """Extract attributes that often carry reasoning / tool-call / multimodal data."""
    out: dict[str, Any] = {}
    for name in _DELTA_ATTRS:
        try:
            val = getattr(delta, name, None)
        except Exception:
            continue
        if val in (None, "", [], {}):
            continue
        out[name] = _serialize_public(val, max_depth=3)
    return out


async def run_openai_stream(
    *, model: str, api_key: str, base_url: str, verbose: bool = False
) -> None:
    import openai

    client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url)

    system = (
        "You are a concise reasoning assistant. "
        "For this test, think step-by-step internally, then give a short final answer."
    )
    user = (
        "How many letters are in the English word 'reasoning'? "
        "Show one short sentence of reasoning before the final integer answer."
    )

    print("=== openai_stream: starting ===", flush=True)
    print(json.dumps({"model": model, "base_url": base_url}, indent=2), flush=True)

    stream = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=512,
        temperature=0.2,
        stream=True,
    )

    chunk_index = 0
    text_buf: list[str] = []
    reasoning_buf: list[str] = []
    interesting_event_count = 0

    async for chunk in stream:
        chunk_index += 1
        choice = chunk.choices[0] if chunk.choices else None
        delta = choice.delta if choice else None

        if delta is None:
            continue

        # Raw-ish snapshot of the whole chunk (often includes id/model/usage on last chunks)
        chunk_bucket = _serialize_public(chunk, max_depth=2)

        delta_keys = _delta_interesting_keys(delta)
        if delta.content:
            text_buf.append(delta.content)

        # OpenAI-compatible "reasoning" fields vary by provider; probe common names.
        for attr in ("reasoning_content", "reasoning"):
            blob = getattr(delta, attr, None)
            if blob:
                reasoning_buf.append(str(blob))

        if delta_keys:
            interesting_event_count += 1
            print(
                f"\n--- chunk {chunk_index} delta ---\n{json.dumps(delta_keys, indent=2, ensure_ascii=False)}",
                flush=True,
            )

        # Occasional full chunk when it carries more than delta (usage, finish_reason, etc.)
        finish = getattr(choice, "finish_reason", None) if choice else None
        usage = getattr(chunk, "usage", None)
        if finish or usage:
            print(
                f"\n--- chunk {chunk_index} meta ---\n"
                f"finish_reason={finish}\nusage={_serialize_public(usage, max_depth=3)}",
                flush=True,
            )

        if verbose:
            if isinstance(chunk_bucket, dict) and chunk_bucket.keys() - {
                "id",
                "object",
                "created",
                "model",
                "choices",
            }:
                shallow = {k: chunk_bucket[k] for k in chunk_bucket if k not in ("choices",)}
                if shallow:
                    print(
                        f"\n--- chunk {chunk_index} extra top-level keys ---\n"
                        f"{json.dumps(shallow, indent=2, ensure_ascii=False)}",
                        flush=True,
                    )

    print("\n=== openai_stream: summary ===", flush=True)
    print(
        json.dumps(
            {
                "chunks_seen": chunk_index,
                "delta_events_with_payload": interesting_event_count,
                "assembled_content_len": sum(len(s) for s in text_buf),
                "assembled_content_preview": "".join(text_buf)[:800],
                "reasoning_field_hits": len(reasoning_buf),
                "reasoning_field_preview": ("".join(reasoning_buf))[:800] or None,
            },
            indent=2,
            ensure_ascii=False,
        ),
        flush=True,
    )


async def run_openai_tools(
    *, model: str, api_key: str, base_url: str, verbose: bool = True
) -> None:
    import openai

    client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url)
    tools = [
        {
            "type": "function",
            "function": {
                "name": "dummy_add",
                "description": "Add two integers (test tool).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "integer"},
                        "b": {"type": "integer"},
                    },
                    "required": ["a", "b"],
                    "additionalProperties": False,
                },
            },
        }
    ]

    print("=== openai_tools: starting ===", flush=True)
    stream = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "Use tools when helpful."},
            {"role": "user", "content": "Use dummy_add to compute 19 + 23, then say the sum in one sentence."},
        ],
        tools=tools,
        max_tokens=512,
        temperature=0.2,
        stream=True,
    )

    idx = 0
    async for chunk in stream:
        idx += 1
        choice = chunk.choices[0] if chunk.choices else None
        delta = choice.delta if choice else None
        if not delta:
            continue
        keys = _delta_interesting_keys(delta)
        if keys and verbose:
            print(
                f"\n--- tool-stream chunk {idx} ---\n{json.dumps(keys, indent=2, ensure_ascii=False)}",
                flush=True,
            )


def _xai_chunk_interesting(chunk: Any, response: Any) -> dict[str, Any] | None:
    """Build one log line only when something changed (quiet mode)."""
    payload: dict[str, Any] = {}
    content = getattr(chunk, "content", None)
    if content:
        payload["content_preview"] = str(content)[:200]

    tc = getattr(chunk, "tool_calls", None)
    if tc:
        payload["tool_calls"] = _serialize_public(tc, max_depth=3)

    chunk_extras: dict[str, Any] = {}
    for name in (
        "reasoning_content",
        "reasoning",
        "citations",
        "inline_citations",
    ):
        try:
            raw = getattr(chunk, name, None)
        except Exception:
            continue
        if raw in (None, "", [], {}):
            continue
        serialized = _serialize_public(raw, max_depth=4)
        if serialized in ("", [], {}):
            continue
        chunk_extras[name] = serialized
    if chunk_extras:
        payload["chunk_extras"] = chunk_extras

    # Omit per-chunk usage here: with verbose_streaming it updates every tick and spams;
    # final usage is printed once after the loop.

    return payload or None


def run_xai_sdk_stream(*, model: str, api_key: str, verbose: bool = False) -> None:
    """
    xAI Python SDK path (sync iterator) — mirrors scout/xai_agent usage patterns.
    """
    try:
        from xai_sdk import Client
        from xai_sdk.chat import system, user
    except ImportError as e:
        print("xai_sdk is not installed. Install with: pip install xai-sdk", file=sys.stderr)
        raise SystemExit(1) from e

    print("=== xai_sdk_stream: starting ===", flush=True)
    client = Client(api_key=api_key)
    chat = client.chat.create(
        model=model,
        tools=[],
        include=["verbose_streaming"],
        max_turns=1,
    )
    chat.append(system("Reply briefly."))
    chat.append(user("Say whether 91 is prime, with one sentence of reasoning."))

    idx = 0
    final_response = None
    reasoning_non_empty_chunks = 0
    content_chunks = 0
    max_reasoning_len = 0
    for response, chunk in chat.stream():
        idx += 1
        final_response = response

        rc = getattr(chunk, "reasoning_content", None) or ""
        if isinstance(rc, str) and rc.strip():
            reasoning_non_empty_chunks += 1
            max_reasoning_len = max(max_reasoning_len, len(rc))
        if getattr(chunk, "content", None):
            content_chunks += 1

        if verbose:
            payload: dict[str, Any] = {"chunk_index": idx}
            if getattr(chunk, "content", None):
                payload["content_preview"] = str(chunk.content)[:200]
            tc = getattr(chunk, "tool_calls", None)
            if tc:
                payload["tool_calls"] = _serialize_public(tc, max_depth=3)
            chunk_extra: dict[str, Any] = {}
            for name in (
                "reasoning_content",
                "reasoning",
                "citations",
                "inline_citations",
            ):
                try:
                    chunk_extra[name] = _serialize_public(
                        getattr(chunk, name, None), max_depth=3
                    )
                except Exception:
                    chunk_extra[name] = "<error>"
            payload["chunk_extras"] = chunk_extra
            usage = getattr(response, "usage", None)
            if usage is not None:
                ud = _maybe_protobuf_to_dict(usage)
                payload["usage_snapshot"] = ud if ud else _serialize_public(usage, max_depth=3)
            print(json.dumps(payload, indent=2, ensure_ascii=False), flush=True)
        else:
            interesting = _xai_chunk_interesting(chunk, response)
            if interesting:
                print(
                    json.dumps({"chunk_index": idx, **interesting}, indent=2, ensure_ascii=False),
                    flush=True,
                )

    print("\n=== xai_sdk_stream: summary ===", flush=True)
    print(
        json.dumps(
            {
                "total_stream_pairs": idx,
                "chunks_with_content": content_chunks,
                "chunks_with_nonempty_reasoning_content": reasoning_non_empty_chunks,
                "max_reasoning_content_len": max_reasoning_len,
            },
            indent=2,
        ),
        flush=True,
    )

    print("\n=== xai_sdk_stream: final usage ===", flush=True)
    if final_response is not None and getattr(final_response, "usage", None) is not None:
        usage = final_response.usage
        ud = _maybe_protobuf_to_dict(usage)
        print(json.dumps(ud if ud else _serialize_public(usage, max_depth=6), indent=2), flush=True)
    else:
        print("(no usage on final response)", flush=True)


async def _amain() -> None:
    parser = argparse.ArgumentParser(description="Grok / xAI reasoning-field probe")
    parser.add_argument(
        "--mode",
        choices=("openai_stream", "openai_tools", "xai_sdk_stream"),
        default="openai_stream",
        help="Which probe to run",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override model id (else env GROK_MODEL or settings.xai_model)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print every stream chunk (very noisy for xai_sdk + verbose_streaming)",
    )
    args = parser.parse_args()

    api_key = _pick_api_key()
    if not api_key:
        print(
            "No API key found. Set GROK_API_KEY or XAI_API_KEY in config/.env.local "
            "or the environment.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    model = _pick_model(args.model)
    base_url = _pick_base_url()

    if args.mode in ("openai_stream", "openai_tools"):
        if args.mode == "openai_stream":
            await run_openai_stream(
                model=model,
                api_key=api_key,
                base_url=base_url,
                verbose=args.verbose,
            )
        else:
            await run_openai_tools(
                model=model,
                api_key=api_key,
                base_url=base_url,
                verbose=args.verbose,
            )
    else:
        # SDK path is sync; run in thread to avoid blocking event loop if embedded elsewhere
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: run_xai_sdk_stream(model=model, api_key=api_key, verbose=args.verbose),
        )


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
