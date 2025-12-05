"""
Scout Intelligence Synthesizer.
Domain-specific logic for Planning and Synthesis using Infrastructure LLM.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from vestry.infrastructure.clients.llm import AsyncLLMClient

from .models import (
    IntelligencePayload,
    MarketDataSnapshot,
    ScoutIntent,
    ScoutTask,
    SearchResult,
    Signal,
)

if TYPE_CHECKING:
    from .memory import MemoryItem


class IntelligenceSynthesizer:
    def __init__(self, llm_client: AsyncLLMClient):
        self.llm = llm_client

    async def plan(
        self, task: ScoutTask, memory_context: list[MemoryItem] = None
    ) -> ScoutIntent:
        """
        Intent Parser: Converts raw user query into an execution plan.
        """
        memory_context = memory_context or []

        fallback = ScoutIntent(
            intent_type="general",
            search_queries=[task.query],
            tickers=[],
            requires_macro=False,
        )

        if not self.llm.enabled:
            return fallback

        system_prompt = (
            "You are Vestry Scout Planner. "
            "Analyze the user's query, context, and history. "
            "Output ONLY a raw JSON object (no markdown, no code blocks) strictly following this schema: "
            "{'intent_type': 'macro'|'company'|'crypto'|'general'|'simulation', "
            "'search_queries': [list of 1-3 specific search strings], "
            "'tickers': [list of relevant tickers e.g. AAPL, BTC-USD], "
            "'requires_macro': boolean, "
            "'simulation_params': {'amount': float, 'currency': 'str'} or null}"
            "\nIf the user asks about spending, travel costs, or future expenses, set intent_type='simulation' "
            "and extract amount and currency (default currency to 'HKD' if not specified)."
        )

        user_prompt = f"Query: {task.query}\nContext: {task.context}\n"

        if memory_context:
            user_prompt += "Relevant Memory:\n"
            for m in memory_context:
                # Truncate memory content to avoid context overflow
                user_prompt += f"- {m.content[:300].replace(chr(10), ' ')}...\n"

        try:
            completion = await self.llm.chat(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=1024,
                temperature=0.1,
                json_mode=True,
            )
            data = self._parse_json_block(completion)
            if not data:
                print(
                    "Planner Warning: LLM returned empty/invalid JSON. Using fallback."
                )
                return fallback
            return ScoutIntent.model_validate(data)
        except Exception as e:
            print(f"Planner Error: {e}")
            return fallback

    async def synthesize(
        self,
        task: ScoutTask,
        intent: ScoutIntent,
        search_results: list[SearchResult],
        market_data: dict[str, MarketDataSnapshot],
        macro_data: dict[str, Any],
        memory_context: list[MemoryItem] = None,
    ) -> IntelligencePayload:
        """
        Synthesizes gathered data into a final IntelligencePayload.
        """
        memory_context = memory_context or []

        if not self.llm.enabled:
            return self._fallback_payload(
                task, intent, search_results, market_data, macro_data
            )

        system_prompt = (
            "You are Vestry Scout. "
            "Synthesize the provided data (Web, Market, Macro, Memory) into a concise intelligence report. "
            "Output JSON strictly matching the schema: "
            "{'summary': 'concise summary', "
            "'signals': [{'type': 'risk'|'opportunity'|'info', 'level': 'low'|'medium'|'high', "
            "'description': '...', 'citation': 'EXACT_URL_FROM_SOURCE'}]}"
            "\nIMPORTANT: For every signal, you MUST provide a 'citation' field with the exact URL where the information came from. Do not leave it null."
        )

        user_prompt = self._build_synthesis_prompt(
            task, search_results, market_data, macro_data, memory_context
        )

        try:
            completion = await self.llm.chat(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=20480,
                temperature=0.1,
                json_mode=True,
            )
            data = self._parse_json_block(completion)

            return IntelligencePayload(
                source="scout:hybrid",
                timestamp="",  # Will set later
                query=task.query,
                intent=intent,
                summary=data.get("summary", "Analysis failed."),
                signals=[Signal.model_validate(s) for s in data.get("signals", [])],
                market_data=market_data,
                macro_data=macro_data,
                source_urls=[r.url for r in search_results],
            )
        except Exception as e:
            print(f"Synthesis Error: {e}")
            return self._fallback_payload(
                task, intent, search_results, market_data, macro_data
            )

    def _build_synthesis_prompt(
        self,
        task: ScoutTask,
        results: list[SearchResult],
        market: dict[str, MarketDataSnapshot],
        macro: dict[str, Any],
        memory: list[MemoryItem],
    ) -> str:
        prompt = [f"Query: {task.query}", "Sources:"]
        for i, res in enumerate(results[:5]):
            prompt.append(f"[{i + 1}] {res.title} ({res.url}): {res.content[:300]}")

        if market:
            prompt.append("\nMarket Data:")
            for t, d in market.items():
                prompt.append(f"{t}: {d.price} {d.currency} (PE: {d.pe_ratio})")

        if macro:
            prompt.append("\nMacro Data:")
            for k, v in macro.items():
                prompt.append(f"{k}: {v}")

        if memory:
            prompt.append("\nLong-term Memory (Past Insights):")
            for m in memory:
                prompt.append(f"- {m.content[:200]}...")

        return "\n".join(prompt)

    def _fallback_payload(
        self, task, intent, results, market, macro
    ) -> IntelligencePayload:
        return IntelligencePayload(
            source="scout:fallback",
            timestamp="",
            query=task.query,
            intent=intent,
            summary=f"Found {len(results)} results. "
            + (f"Market data for {len(market)} tickers." if market else ""),
            signals=[
                Signal(type="info", level="low", description=r.title, citation=r.url)
                for r in results[:3]
            ],
            market_data=market,
            macro_data=macro,
            source_urls=[r.url for r in results],
        )

    def _parse_json_block(self, text: str) -> dict[str, Any]:
        """Parse JSON from LLM output with multiple fallback strategies."""
        if not text or not text.strip():
            print("[Scout LLM] Empty response from LLM")
            return {}

        # Strategy 1: Direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            print(f"[Scout LLM] Direct parse failed: {e}")

        # Strategy 2: Strip markdown code blocks
        clean_text = re.sub(
            r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE
        )
        try:
            return json.loads(clean_text)
        except json.JSONDecodeError as e:
            print(f"[Scout LLM] Clean parse failed: {e}")

        # Strategy 3: Extract JSON object with regex
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            json_str = match.group(0)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError as e:
                print(f"[Scout LLM] Regex extract failed: {e}")

                # Strategy 4: Try to repair truncated JSON
                repaired = self._repair_truncated_json(json_str)
                if repaired:
                    try:
                        return json.loads(repaired)
                    except json.JSONDecodeError:
                        pass

        print(
            f"[Scout LLM] All parse strategies failed. Raw output ({len(text)} chars):"
        )
        print(f"[Scout LLM] {text[:800]}...")
        return {}

    def _repair_truncated_json(self, text: str) -> str | None:
        """Attempt to repair truncated JSON by closing open brackets."""
        # Count brackets
        open_braces = text.count("{") - text.count("}")
        open_brackets = text.count("[") - text.count("]")

        if open_braces <= 0 and open_brackets <= 0:
            return None  # Not a truncation issue

        # Find the last complete value (ends with ", or ] or })
        # Remove incomplete trailing content
        repaired = text.rstrip()

        # Remove incomplete string value
        if repaired.endswith('"'):
            # Find the opening quote
            last_quote = repaired.rfind('"', 0, len(repaired) - 1)
            if last_quote > 0:
                # Check if this is a key or value
                before = repaired[:last_quote].rstrip()
                if before.endswith(":"):
                    # It's an incomplete value, remove from the key
                    colon_pos = before.rfind(":")
                    key_start = repaired.rfind('"', 0, colon_pos)
                    if key_start > 0:
                        repaired = repaired[:key_start].rstrip().rstrip(",")

        # Remove trailing incomplete content after last comma
        for ending in [',"', ', "', ',"', ': "', ':"']:
            if ending in repaired:
                last_pos = repaired.rfind(ending)
                if last_pos > len(repaired) // 2:  # Only if in latter half
                    repaired = repaired[:last_pos]
                    break

        # Close remaining brackets
        repaired = repaired.rstrip().rstrip(",")
        repaired += "]" * open_brackets + "}" * open_braces

        print(
            f"[Scout LLM] Attempted JSON repair: added {open_brackets}x']' and {open_braces}x'}}'"
        )
        return repaired
