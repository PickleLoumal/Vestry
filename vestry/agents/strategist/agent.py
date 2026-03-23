"""
agents/strategist/agent.py
StrategistAgent: Virtual CFO synthesizer.

v6.0 Architecture (Citation-Free):
- System prompt imported from vestry.prompts.strategist.system
- Data formatting extracted to formatters.py
- Agent focuses on orchestration only
- Citations removed from LLM output (Guardian handles post-hoc verification)
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncGenerator
from typing import Any, Literal

from langfuse import observe

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger
from vestry.prompts.strategist.system import build_system_prompt
from vestry.presentation.schemas.streaming import FactRow

from .formatters import (
    format_fact_catalog,
    format_memory_context,
    format_quant_data,
    format_scout_data,
)
from .models import Citation, StrategistOutput

logger = get_logger(__name__)


class StrategistAgent:
    """
    Virtual CFO that synthesizes financial data into actionable advice.
    
    Responsibilities:
    - Orchestrate LLM call with structured prompts
    - Handle fallback when LLM unavailable
    
    Does NOT:
    - Generate inline citations (Guardian handles post-hoc verification)
    - Make UI/routing decisions (markdown-first output)
    - Build prompts inline (uses external modules)
    """

    def __init__(self, provider: Literal["xai", "gemini"] | None = None):
        """
        Initialize Strategist Agent.

        Args:
            provider: LLM provider to use. Defaults to settings.llm_provider.
        """
        self.llm = AsyncLLMClient(provider=provider)

    @observe(name="strategist_synthesize")
    async def synthesize(
        self,
        scout: dict[str, Any] | None,
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
        memory_context: Any | None = None,
        cfo_knowledge: list[KnowledgeEntry] | None = None,
    ) -> StrategistOutput:
        """
        Generate markdown CFO analysis.

        Args:
            scout: Market intelligence from Scout agent (optional)
            quant: Financial data from Quant agent
            issues: Data integrity issues from Guardian
            user_query: Original user query
            memory_context: Conversation history for follow-ups (optional)
            cfo_knowledge: RAG-retrieved CFO principles (optional)

        Returns:
            StrategistOutput with markdown and source citations
        """
        start_time = time.time()
        logger.info(
            "strategist_synthesize_start",
            query=user_query[:100] if user_query else "(empty)",
            scout_available=scout is not None,
            quant_keys_count=len(quant),
            has_cfo_knowledge=bool(cfo_knowledge),
        )

        # Fast path if LLM disabled
        if not self.llm.enabled:
            logger.info("strategist_fallback", reason="llm_disabled")
            return self._fallback_synthesize(quant)

        try:
            # ═══════════════════════════════════════════════════════════════
            # 1. BUILD SYSTEM PROMPT (from external module)
            # ═══════════════════════════════════════════════════════════════
            system_prompt = build_system_prompt(cfo_knowledge)

            # ═══════════════════════════════════════════════════════════════
            # 2. BUILD USER PROMPT (data injection)
            # ═══════════════════════════════════════════════════════════════
            user_prompt = self._build_user_prompt(
                user_query=user_query,
                quant=quant,
                scout=scout or {},
                issues=issues,
                memory_context=memory_context,
            )

            # ═══════════════════════════════════════════════════════════════
            # 3. LLM CALL
            # ═══════════════════════════════════════════════════════════════
            # v6.0: Increased token limit to allow full CFO analysis
            # Simple queries self-regulate via prompt instructions
            # Complex queries need 800-1500 words (~1200-2250 tokens)
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=4096,
                temperature=1.0,
                enable_web_search=True,
            )

            markdown = completion.strip() or "Analysis complete."

            # ═══════════════════════════════════════════════════════════════
            # 4. EXTRACT CITATIONS FROM SCOUT
            # ═══════════════════════════════════════════════════════════════
            source_citations, source_urls = self._extract_scout_citations(scout)

            output = StrategistOutput(
                markdown=markdown,
                source_citations=source_citations,
                source_urls=source_urls,
            )

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                "strategist_synthesize_complete",
                duration_ms=duration_ms,
                markdown_len=len(markdown),
            )

            return output

        except Exception as e:
            logger.exception("strategist_synthesize_error", error=str(e))
            return self._fallback_synthesize(quant)

    @observe(name="strategist_synthesize_stream")
    async def synthesize_stream(
        self,
        scout: dict[str, Any] | None,
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
        memory_context: Any | None = None,
        cfo_knowledge: list[KnowledgeEntry] | None = None,
        facts: list[FactRow] | None = None,
        markdown_compat: bool = False,
    ) -> AsyncGenerator[str, None]:
        """
        Stream Strategist output either as compact opcode lines or markdown tokens.

        Structured mode (default):
        - yields one compact opcode JSON line at a time
        - opcode lines are newline-delimited in the LLM stream and re-buffered here

        Compatibility mode:
        - set `markdown_compat=True`
        - yields legacy markdown deltas for NDJSON clients / safe fallback

        Note: Citation-free output. Guardian handles post-hoc verification
        and citation injection on user request.

        Args:
            scout: Market intelligence from Scout agent (optional)
            quant: Financial data from Quant agent
            issues: Data integrity issues from Guardian
            user_query: Original user query
            memory_context: Conversation history for follow-ups (optional)
            cfo_knowledge: RAG-retrieved CFO principles (optional)

        Yields:
            str: Compact opcode lines or markdown deltas depending on `markdown_compat`
        """
        start_time = time.time()
        logger.info(
            "strategist_synthesize_stream_start",
            query=user_query[:100] if user_query else "(empty)",
            scout_available=scout is not None,
            quant_keys_count=len(quant),
            has_cfo_knowledge=bool(cfo_knowledge),
            markdown_compat=markdown_compat,
            fact_count=len(facts or []),
        )

        if not self.llm.enabled:
            logger.info("strategist_stream_fallback", reason="llm_disabled")
            fallback = self._fallback_synthesize(quant)
            if markdown_compat:
                yield fallback.markdown
            else:
                for line in self._encode_fallback_markdown_as_opcodes(fallback.markdown):
                    yield line
            return

        try:
            system_prompt = build_system_prompt(cfo_knowledge)
            user_prompt = self._build_user_prompt(
                user_query=user_query,
                quant=quant,
                scout=scout or {},
                issues=issues,
                memory_context=memory_context,
                facts=facts or [],
                structured=not markdown_compat,
            )

            token_count = 0
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]

            if markdown_compat:
                async for token in self.llm.chat_stream(
                    messages=messages,
                    max_tokens=4096,
                    temperature=1.0,
                ):
                    token_count += 1
                    yield token
            else:
                async for line in self._stream_compact_opcode_lines(messages):
                    token_count += 1
                    yield line

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                "strategist_synthesize_stream_complete",
                duration_ms=duration_ms,
                token_count=token_count,
                markdown_compat=markdown_compat,
            )

        except Exception as e:
            logger.exception("strategist_synthesize_stream_error", error=str(e))
            fallback = self._fallback_synthesize(quant)
            if markdown_compat:
                yield fallback.markdown
            else:
                for line in self._encode_fallback_markdown_as_opcodes(fallback.markdown):
                    yield line

    async def close(self):
        await self.llm.close()

    # =========================================================================
    # User Prompt Building
    # =========================================================================

    def _build_user_prompt(
        self,
        user_query: str,
        quant: dict[str, Any],
        scout: dict[str, Any],
        issues: list[str],
        memory_context: Any | None = None,
        facts: list[FactRow] | None = None,
        structured: bool = False,
    ) -> str:
        """
        Build user prompt with injected data.
        
        Structure:
        1. Data Availability Header (anti-hallucination signal)
        2. Conversation History (if available)
        3. User Query
        4. Quant Financial Data
        5. Scout Market Intelligence
        6. Data Issues (if any)
        """
        parts: list[str] = []

        # 0. Data availability header (critical anti-hallucination signal)
        parts.append(self._build_data_availability_header(quant, scout))

        # 1. Memory context
        if memory_section := format_memory_context(memory_context):
            parts.append(memory_section)

        # 2. User query
        parts.append(f"## User Query\n{user_query or 'General financial overview'}")

        # 3. Quant data
        quant_section, _ = format_quant_data(quant)
        if quant_section:
            parts.append(quant_section)

        # 4. Scout data
        if scout_section := format_scout_data(scout):
            parts.append(scout_section)

        # 5. Issues
        if issues:
            parts.append(f"## Data Issues\n- " + "\n- ".join(issues[:3]))

        if structured:
            parts.append(self._build_opcode_output_contract(facts or []))

        return "\n\n".join(parts)

    @staticmethod
    def _build_data_availability_header(
        quant: dict[str, Any],
        scout: dict[str, Any],
    ) -> str:
        """
        Build explicit data availability header to prevent hallucination.
        
        Tells the Strategist exactly what data is available and what is NOT.
        This is the primary anti-hallucination mechanism: the LLM cannot
        fabricate numbers for data sources marked as UNAVAILABLE.
        """
        lines = ["## Data Availability (READ BEFORE RESPONDING)"]

        # Check quant data availability
        has_quant = bool(quant)
        has_metrics = bool(quant.get("metrics")) if has_quant else False
        has_simulation = bool(quant.get("simulation")) if has_quant else False
        has_net_worth = bool(
            quant.get("metrics", {}).get("net_worth")
        ) if has_quant else False
        has_runway = bool(
            quant.get("metrics", {}).get("survival_runway")
        ) if has_quant else False
        has_risk = bool(quant.get("risk_assessment")) if has_quant else False

        if not has_quant:
            lines.append(
                "- Quant (User Finances): UNAVAILABLE -- "
                "Do NOT generate any user financial metrics "
                "(no net worth, no liquid assets, no runway, no burn rate, "
                "no opportunity cost, no concentration ratio)"
            )
        else:
            available = []
            if has_net_worth:
                available.append("net_worth")
            if has_runway:
                available.append("runway")
            if has_simulation:
                available.append("simulation")
            if has_risk:
                available.append("risk_assessment")
            # Detect and display user's base currency prominently
            # CRITICAL: expense_currency (from simulation) is the EXPENSE's currency,
            # NOT the user's base currency. User assets are always in base_currency.
            base_currency = "HKD"
            if nw_data := quant.get("metrics", {}).get("net_worth"):
                if isinstance(nw_data, dict):
                    base_currency = nw_data.get("base_currency", "HKD")
            lines.append(
                f"- Quant (User Finances): AVAILABLE -- "
                f"Base currency: {base_currency} | "
                f"Fields: {', '.join(available) if available else 'basic'}"
            )
            lines.append(
                f"  IMPORTANT: User's financial data is in {base_currency}. "
                f"All user metrics (net worth, assets, runway, burn rate) "
                f"MUST be reported in {base_currency}. Do NOT relabel as another currency."
            )

        # Check scout data availability
        has_scout = bool(scout)
        if not has_scout:
            lines.append(
                "- Scout (Market Data): UNAVAILABLE -- "
                "Do NOT generate market prices, web search results, or external data"
            )
        else:
            scout_sources = []
            if scout.get("summary"):
                scout_sources.append("web_search")
            if scout.get("market_data"):
                scout_sources.append("market_data")
            if scout.get("extracted_price"):
                scout_sources.append(f"extracted_price={scout['extracted_price']}")
            lines.append(
                f"- Scout (Market Data): AVAILABLE -- "
                f"Sources: {', '.join(scout_sources) if scout_sources else 'basic'}"
            )

        # Check FX rates availability (may be in quant data or injected into scout)
        has_fx = bool(
            quant.get("metrics", {}).get("fx_rates")
            or quant.get("fx_rates")
            or scout.get("fx_rates")
        )
        if not has_fx:
            lines.append(
                "- FX Rates: UNAVAILABLE -- "
                "Do NOT convert between currencies. "
                "State prices in their original currency only."
            )
        else:
            lines.append("- FX Rates: AVAILABLE")

        lines.append(
            "\n**RULE: You may ONLY use numbers from the data sections below. "
            "For any UNAVAILABLE data source, explicitly state the data is missing.**"
        )

        return "\n".join(lines)

    # =========================================================================
    # Helpers
    # =========================================================================

    def _extract_scout_citations(
        self, scout: dict[str, Any] | None
    ) -> tuple[list[Citation], list[str]]:
        """Extract citations and URLs from Scout data."""
        if not scout:
            return [], []

        citations: list[Citation] = []
        for cite in scout.get("structured_citations", [])[:5]:
            if isinstance(cite, dict):
                citations.append(
                    Citation(
                        id=str(cite.get("id", "")),
                        url=cite.get("url", ""),
                        source_type=cite.get("source_type", "web"),
                        text_snippet=cite.get("text_snippet", "")[:200]
                        if cite.get("text_snippet")
                        else "",
                    )
                )

        urls = scout.get("source_urls", [])
        return citations, urls

    @staticmethod
    def _build_opcode_output_contract(facts: list[FactRow]) -> str:
        return "\n\n".join(
            [
                "## Output Contract",
                "Return ONLY newline-delimited compact JSON opcodes. Emit exactly one JSON object per line.",
                (
                    "Allowed opcodes (v1 only):\n"
                    '{"o":"open","k":"p"}\n'
                    '{"o":"open","k":"h"}\n'
                    '{"o":"open","k":"b"}\n'
                    '{"o":"txt","v":"Your runway is "}\n'
                    '{"o":"fact","id":"fact_0001"}\n'
                    '{"o":"close"}'
                ),
                (
                    "Rules:\n"
                    "- Use only `open`, `close`, `txt`, and `fact`\n"
                    "- `k` maps to: `p` paragraph, `h` heading, `b` bullet_item\n"
                    "- Never emit markdown, code fences, prose outside JSON, arrays, or comments\n"
                    "- Never emit `br` or `bullet` in v1\n"
                    "- Use `fact` for any numeric value already present in the fact catalog\n"
                    "- Use `txt` for plain prose only"
                ),
                format_fact_catalog(facts),
            ]
        )

    async def _stream_compact_opcode_lines(
        self,
        messages: list[dict[str, str]],
    ) -> AsyncGenerator[str, None]:
        buffer = ""
        async for token in self.llm.chat_stream(
            messages=messages,
            max_tokens=4096,
            temperature=0.2,
        ):
            buffer += token
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                stripped = line.strip()
                if stripped:
                    yield stripped

        tail = buffer.strip()
        if tail:
            yield tail

    @staticmethod
    def _encode_fallback_markdown_as_opcodes(markdown: str) -> list[str]:
        text = StrategistAgent._fallback_markdown_to_plain_text(markdown)
        return [
            json.dumps({"o": "open", "k": "p"}, separators=(",", ":")),
            json.dumps({"o": "txt", "v": text}, separators=(",", ":"), ensure_ascii=False),
            json.dumps({"o": "close"}, separators=(",", ":")),
        ]

    @staticmethod
    def _fallback_markdown_to_plain_text(markdown: str) -> str:
        """Sanitize legacy markdown so structured fallback stays plain prose only."""
        text = markdown.strip()
        if not text:
            return "Analysis complete."

        text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
        text = re.sub(r"(?m)^\s*>\s?", "", text)
        text = re.sub(r"(?m)^\s*[-*+]\s+", "", text)
        text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
        text = re.sub(r"__(.*?)__", r"\1", text)
        text = re.sub(r"`([^`]+)`", r"\1", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip() or "Analysis complete."

    def _fallback_synthesize(self, quant: dict[str, Any]) -> StrategistOutput:
        """Simple fallback when LLM is unavailable."""
        metrics = quant.get("metrics", {})
        currency = "HKD"

        # Net worth summary
        if nw := metrics.get("net_worth"):
            if isinstance(nw, dict):
                currency = nw.get("base_currency", "HKD")
                net_worth = nw.get("net_worth", 0)
                markdown = f"Your net worth is {currency} {net_worth:,.0f}."

                if runway := metrics.get("survival_runway"):
                    if isinstance(runway, dict):
                        months = runway.get("months", 0)
                        markdown += f" Runway: {months:.1f} months."

                return StrategistOutput(markdown=markdown, confidence=0.2)

        # Simulation summary
        if sim := quant.get("simulation"):
            currency = sim.get("expense_currency", "HKD")
            expense = sim.get(
                "expense_buffered_reporting_amount",
                sim.get("expense_buffered_hkd", 0),
            )
            reporting_currency = sim.get("reporting_currency", currency)
            runway_after = sim.get("runway_post_months", 0)
            status = sim.get("status", "Unknown")

            markdown = (
                f"**{status}**: Expense of {reporting_currency} {expense:,.0f} "
                f"would leave {runway_after:.1f} months runway."
            )
            return StrategistOutput(markdown=markdown, confidence=0.2)

        return StrategistOutput(markdown="Analysis complete.", confidence=0.1)
