"""
Scout Intelligence Synthesizer.
Domain-specific logic for Planning and Synthesis using Infrastructure LLM.

Architecture (v2.2 - Enhanced Observability):
- Uses the local prompt registry for centralized prompt management
- Supports component composition from shared atoms
- Structured logging with context
- Langfuse tracing for observability
- Performance metrics tracking
"""

from __future__ import annotations

import json
import re
import time
from typing import TYPE_CHECKING, Any

from langfuse import observe

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.logging import get_logger
from vestry.prompts import PromptAssembler, get_date_header, get_prompt_assembler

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

logger = get_logger(__name__)


class IntelligenceSynthesizer:
    def __init__(
        self,
        llm_client: AsyncLLMClient,
        prompt_assembler: PromptAssembler | None = None,
    ):
        self.llm = llm_client
        self.prompts = prompt_assembler or get_prompt_assembler()

    def _slot_client(self) -> tuple[AsyncLLMClient, str | None, bool]:
        """Return (client, model, owns_client) for the scout model slot."""
        from vestry.runtime.model_routing import ModelSlot, open_llm

        try:
            client, binding = open_llm(ModelSlot.SCOUT)
            return client, binding.model, True
        except RuntimeError:
            return self.llm, None, False

    @observe(name="scout_plan")
    async def plan(
        self, task: ScoutTask, memory_context: list[MemoryItem] | None = None
    ) -> ScoutIntent:
        """
        Intent Parser: Converts raw user query into an execution plan.
        """
        start_time = time.time()
        memory_context = memory_context or []

        logger.info(
            "scout_plan_start",
            query=task.query[:100] if task.query else "(empty)",
            context_count=len(task.context),
            memory_items=len(memory_context),
            depth=task.depth,
        )

        fallback = ScoutIntent(
            intent_type="general",
            search_queries=[task.query],
            tickers=[],
            requires_macro=False,
        )

        llm, model, owns_llm = self._slot_client()
        if not llm.enabled:
            logger.info("scout_plan_fallback", reason="llm_disabled")
            if owns_llm:
                await llm.close()
            return fallback

        try:
            # Build system prompt from atomic components
            prompt_start = time.time()
            system_prompt = self.prompts.build(
                "scout/planner-v1",
                components=[
                    "shared/rules/json-output-strict",
                ],
            )
            system_prompt = f"{get_date_header()}\n\n{system_prompt}"

            user_prompt = f"Query: {task.query}\nContext: {task.context}\n"

            if memory_context:
                user_prompt += "Relevant Memory:\n"
                for m in memory_context:
                    # Truncate memory content to avoid context overflow
                    user_prompt += f"- {m.content[:300].replace(chr(10), ' ')}...\n"

            prompt_build_time = time.time() - prompt_start
            logger.debug(
                "scout_plan_prompt_built",
                prompt_build_ms=int(prompt_build_time * 1000),
                system_prompt_len=len(system_prompt),
                user_prompt_len=len(user_prompt),
            )

            # LLM inference
            llm_start = time.time()
            from vestry.infrastructure.ai_usage import ai_usage_scope

            with ai_usage_scope(scenario="scout"):
                completion = await llm.chat(
                    [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    max_tokens=1024,
                    temperature=0.1,
                    json_mode=True,
                    model=model,
                )
            llm_time = time.time() - llm_start
            logger.debug(
                "scout_plan_llm_complete",
                llm_ms=int(llm_time * 1000),
                response_len=len(completion),
            )

            # Parse response
            parse_start = time.time()
            data = self._parse_json_block(completion)
            if not data:
                logger.warning(
                    "scout_plan_invalid_json",
                    response_preview=completion[:200],
                )
                return fallback

            intent = ScoutIntent.model_validate(data)
            parse_time = time.time() - parse_start
            total_time = time.time() - start_time

            logger.info(
                "scout_plan_complete",
                total_ms=int(total_time * 1000),
                parse_ms=int(parse_time * 1000),
                intent_type=intent.intent_type,
                search_queries_count=len(intent.search_queries),
                tickers_count=len(intent.tickers),
                requires_macro=intent.requires_macro,
            )

            return intent

        except Exception as e:
            total_time = time.time() - start_time
            logger.exception(
                "scout_plan_error",
                error=str(e),
                error_type=type(e).__name__,
                total_ms=int(total_time * 1000),
                query=task.query[:100] if task.query else "(empty)",
            )
            return fallback
        finally:
            if owns_llm:
                await llm.close()

    @observe(name="scout_synthesize")
    async def synthesize(
        self,
        task: ScoutTask,
        intent: ScoutIntent,
        search_results: list[SearchResult],
        market_data: dict[str, MarketDataSnapshot],
        macro_data: dict[str, Any],
        memory_context: list[MemoryItem] | None = None,
    ) -> IntelligencePayload:
        """
        Synthesizes gathered data into a final IntelligencePayload.
        """
        start_time = time.time()
        memory_context = memory_context or []

        logger.info(
            "scout_synthesize_start",
            query=task.query[:100] if task.query else "(empty)",
            intent_type=intent.intent_type,
            search_results_count=len(search_results),
            market_tickers_count=len(market_data),
            macro_keys_count=len(macro_data),
            memory_items=len(memory_context),
        )

        llm, model, owns_llm = self._slot_client()
        if not llm.enabled:
            logger.info("scout_synthesize_fallback", reason="llm_disabled")
            if owns_llm:
                await llm.close()
            return self._fallback_payload(
                task, intent, search_results, market_data, macro_data
            )

        try:
            # Build system prompt from atomic components
            prompt_start = time.time()
            system_prompt = self.prompts.build(
                "scout/synthesizer-v1",
                components=[
                    "shared/rules/json-output-strict",
                ],
            )
            system_prompt = f"{get_date_header()}\n\n{system_prompt}"

            user_prompt = self._build_synthesis_prompt(
                task, search_results, market_data, macro_data, memory_context
            )

            prompt_build_time = time.time() - prompt_start

            logger.debug(
                "scout_synthesize_prompt_built",
                prompt_build_ms=int(prompt_build_time * 1000),
                system_prompt_len=len(system_prompt),
                user_prompt_len=len(user_prompt),
            )

            # LLM inference
            llm_start = time.time()
            from vestry.infrastructure.ai_usage import ai_usage_scope

            with ai_usage_scope(scenario="scout"):
                completion = await llm.chat(
                    [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    max_tokens=20480,
                    temperature=0.1,
                    json_mode=True,
                    model=model,
                )
            llm_time = time.time() - llm_start
            logger.debug(
                "scout_synthesize_llm_complete",
                llm_ms=int(llm_time * 1000),
                response_len=len(completion),
            )

            # Parse and validate
            parse_start = time.time()
            data = self._parse_json_block(completion)

            if not data:
                logger.warning(
                    "scout_synthesize_invalid_json",
                    response_preview=completion[:200],
                )
                return self._fallback_payload(
                    task, intent, search_results, market_data, macro_data
                )

            signals = [Signal.model_validate(s) for s in data.get("signals", [])]

            # Extract price fields (Phase 4: Price extraction for affordability)
            extracted_price = data.get("extracted_price")
            price_breakdown = data.get("price_breakdown")

            # Validate extracted_price is a number
            if extracted_price is not None:
                try:
                    extracted_price = float(extracted_price)
                except (TypeError, ValueError):
                    extracted_price = None

            payload = IntelligencePayload(
                source="scout:hybrid",
                timestamp="",  # Will set later
                query=task.query,
                intent=intent,
                summary=data.get("summary", "Analysis failed."),
                signals=signals,
                market_data=market_data,
                macro_data=macro_data,
                source_urls=[r.url for r in search_results],
                extracted_price=extracted_price,
                price_breakdown=price_breakdown,
            )

            parse_time = time.time() - parse_start
            total_time = time.time() - start_time

            logger.info(
                "scout_synthesize_complete",
                total_ms=int(total_time * 1000),
                parse_ms=int(parse_time * 1000),
                signals_count=len(signals),
                summary_len=len(payload.summary),
                extracted_price=extracted_price,
            )

            return payload

        except Exception as e:
            total_time = time.time() - start_time
            logger.exception(
                "scout_synthesize_error",
                error=str(e),
                error_type=type(e).__name__,
                total_ms=int(total_time * 1000),
                query=task.query[:100] if task.query else "(empty)",
                search_results_count=len(search_results),
            )
            return self._fallback_payload(
                task, intent, search_results, market_data, macro_data
            )
        finally:
            if owns_llm:
                await llm.close()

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
            logger.warning("scout_parse_json_empty_response")
            return {}

        # Strategy 1: Direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            logger.debug(
                "scout_parse_json_direct_failed",
                error=str(e),
                strategy="direct",
            )

        # Strategy 2: Strip markdown code blocks
        clean_text = re.sub(
            r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE
        )
        try:
            return json.loads(clean_text)
        except json.JSONDecodeError as e:
            logger.debug(
                "scout_parse_json_clean_failed",
                error=str(e),
                strategy="markdown_strip",
            )

        # Strategy 3: Extract JSON object with regex
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            json_str = match.group(0)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError as e:
                logger.debug(
                    "scout_parse_json_regex_failed",
                    error=str(e),
                    strategy="regex_extract",
                )

                # Strategy 4: Try to repair truncated JSON
                repaired = self._repair_truncated_json(json_str)
                if repaired:
                    try:
                        result = json.loads(repaired)
                        logger.info(
                            "scout_parse_json_repaired",
                            strategy="truncation_repair",
                        )
                        return result
                    except json.JSONDecodeError:
                        logger.debug(
                            "scout_parse_json_repair_failed",
                            strategy="truncation_repair",
                        )

        logger.warning(
            "scout_parse_json_all_strategies_failed",
            response_len=len(text),
            response_preview=text[:200],
        )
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

        logger.debug(
            "scout_repair_truncated_json",
            added_brackets=open_brackets,
            added_braces=open_braces,
        )
        return repaired
