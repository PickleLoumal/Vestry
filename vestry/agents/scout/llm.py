"""
Async LLM wrapper with Pydantic validation.
Implements Intent Parsing and Intelligence Synthesis.
"""
from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional, Any

import httpx
from .models import (
    ScoutTask, 
    ScoutIntent, 
    IntelligencePayload, 
    SearchResult, 
    MarketDataSnapshot,
    Signal
)
# Import MemoryItem for type hinting only (avoid circular import if possible, 
# or rely on 'from __future__ import annotations')
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .memory import MemoryItem


class AsyncLLMClient:
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: int = 30,
    ):
        # Prioritize local configuration for LLM
        # Default to localhost:11434 (Ollama) if not specified
        self.base_url = (
            base_url 
            or os.getenv("LOCAL_LLM_BASE_URL") 
            or os.getenv("OPENAI_BASE_URL") 
            or "http://localhost:11434/v1"
        ).rstrip("/")
        
        # Default to qwen/qwen3-8b as requested
        self.model = (
            model 
            or os.getenv("LOCAL_LLM_MODEL") 
            or os.getenv("OPENAI_MODEL") 
            or "qwen/qwen3-8b"
        )
        
        self.api_key = api_key or os.getenv("LOCAL_LLM_API_KEY") or "ollama"
        self.timeout = timeout
        self.client = httpx.AsyncClient(timeout=float(timeout))
        
        print(f"LLM Client initialized: {self.model} at {self.base_url}")

    async def close(self):
        await self.client.aclose()

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    async def chat(self, messages: List[Dict[str, str]], max_tokens: int = 512, temperature: float = 0.2, json_mode: bool = False) -> str:
        if not self.enabled:
            raise RuntimeError("Local LLM endpoint not configured")

        # Handle base_url ensuring /v1/chat/completions is correctly formed
        # If base_url ends with /v1, strip it temporarily to avoid duplication
        base = self.base_url
        if base.endswith("/v1"):
            base = base[:-3]
        
        url = f"{base}/v1/chat/completions"
        
        # Debug print to trace the actual URL being called
        print(f"DEBUG: LLM Request URL: {url}")

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        resp = await self.client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("LLM returned no choices")
        return choices[0]["message"]["content"]


class IntelligenceSynthesizer:
    def __init__(self, llm_client: AsyncLLMClient):
        self.llm = llm_client

    async def plan(self, task: ScoutTask, memory_context: List[MemoryItem] = None) -> ScoutIntent:
        """
        Intent Parser: Converts raw user query into an execution plan.
        """
        memory_context = memory_context or []
        
        fallback = ScoutIntent(
            intent_type="general",
            search_queries=[task.query],
            tickers=[],
            requires_macro=False
        )

        if not self.llm.enabled:
            return fallback

        system_prompt = (
            "You are Vestry Scout Planner. "
            "Analyze the user's query, context, and history. "
            "Output a JSON object strictly following this schema: "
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
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                max_tokens=256,
                temperature=0.1,
                json_mode=True
            )
            data = self._parse_json_block(completion)
            return ScoutIntent.model_validate(data)
        except Exception as e:
            print(f"Planner Error: {e}")
            return fallback

    async def synthesize(
        self,
        task: ScoutTask,
        intent: ScoutIntent,
        search_results: List[SearchResult],
        market_data: Dict[str, MarketDataSnapshot],
        macro_data: Dict[str, Any],
        memory_context: List[MemoryItem] = None,
    ) -> IntelligencePayload:
        """
        Synthesizes gathered data into a final IntelligencePayload.
        """
        memory_context = memory_context or []
        
        if not self.llm.enabled:
            return self._fallback_payload(task, intent, search_results, market_data, macro_data)

        system_prompt = (
            "You are Vestry Scout. "
            "Synthesize the provided data (Web, Market, Macro, Memory) into a concise intelligence report. "
            "Output JSON strictly matching the schema: "
            "{'summary': 'concise summary', "
            "'signals': [{'type': 'risk'|'opportunity'|'info', 'level': 'low'|'medium'|'high', "
            "'description': '...', 'citation': 'url_from_source'}]}"
        )

        user_prompt = self._build_synthesis_prompt(task, search_results, market_data, macro_data, memory_context)

        try:
            completion = await self.llm.chat(
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                max_tokens=1024,
                temperature=0.1,
                json_mode=True
            )
            data = self._parse_json_block(completion)
            
            return IntelligencePayload(
                source="scout:hybrid",
                timestamp="", # Will set later
                query=task.query,
                intent=intent,
                summary=data.get("summary", "Analysis failed."),
                signals=[Signal.model_validate(s) for s in data.get("signals", [])],
                market_data=market_data,
                macro_data=macro_data,
                source_urls=[r.url for r in search_results]
            )
        except Exception as e:
            print(f"Synthesis Error: {e}")
            return self._fallback_payload(task, intent, search_results, market_data, macro_data)

    def _build_synthesis_prompt(
        self,
        task: ScoutTask,
        results: List[SearchResult],
        market: Dict[str, MarketDataSnapshot],
        macro: Dict[str, Any],
        memory: List[MemoryItem]
    ) -> str:
        prompt = [f"Query: {task.query}", "Sources:"]
        for i, res in enumerate(results[:5]):
            prompt.append(f"[{i+1}] {res.title} ({res.url}): {res.content[:300]}")
        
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

    def _fallback_payload(self, task, intent, results, market, macro) -> IntelligencePayload:
        return IntelligencePayload(
            source="scout:fallback",
            timestamp="",
            query=task.query,
            intent=intent,
            summary=f"Found {len(results)} results. " + (f"Market data for {len(market)} tickers." if market else ""),
            signals=[
                Signal(type="info", level="low", description=r.title, citation=r.url)
                for r in results[:3]
            ],
            market_data=market,
            macro_data=macro,
            source_urls=[r.url for r in results]
        )

    def _parse_json_block(self, text: str) -> Dict[str, Any]:
        try:
            return json.loads(text)
        except:
            match = re.search(r"\{.*\}", text, flags=re.S)
            if match:
                return json.loads(match.group(0))
            return {}
