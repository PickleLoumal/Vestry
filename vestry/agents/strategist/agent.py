"""
agents/strategist/agent.py
StrategistAgent: CFO Orchestrator.
Aggregates Scout, Guardian, Quant outputs, generates advice via LLM with Pydantic validation.

Architecture (v2.1 - Atomic Prompts):
- Uses PromptAssembler for centralized prompt management
- Supports component composition from shared atoms
- Fallback handling via prompt_fallbacks registry

Architecture (v3.0 - SDUI):
- New synthesize_sdui() method for semantic intent output
- Uses STRATEGIST_SDUI_V3 prompt for intent-only responses
- Returns StrategistOutputV2 with display_intent
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from langfuse import observe

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.logging import get_logger
from vestry.prompts import PromptAssembler, get_prompt_assembler
from vestry.prompts.strategist import STRATEGIST_CFO
from vestry.prompts.strategist.synthesis import STRATEGIST_SDUI_V3

from .models import Assessment, StrategistOutput, StrategistOutputV2
from .prompts import build_synthesis_prompt

logger = get_logger(__name__)


class StrategistAgent:
    def __init__(self, prompt_assembler: PromptAssembler | None = None):
        self.llm = AsyncLLMClient()
        self.prompts = prompt_assembler or get_prompt_assembler()

    @observe(name="strategist_synthesize")
    async def synthesize(
        self,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
    ) -> dict[str, Any]:
        """
        Generate synthesized advice.
        Returns a dictionary to maintain compatibility with the Pipeline.
        """
        total_start = time.time()
        print("[Strategist] 🧠 synthesize() START")
        print(
            f"[Strategist]   Query: '{user_query[:50]}...'"
            if user_query
            else "[Strategist]   Query: (empty)"
        )
        print(f"[Strategist]   Scout data: {len(scout)} keys")
        print(f"[Strategist]   Quant data: {len(quant)} keys")
        print(f"[Strategist]   Issues: {len(issues)}")

        # 1. Fast Path / Fallback
        if not self.llm.enabled:
            print("[Strategist] ⚡ LLM disabled, using fallback")
            result = self._fallback_synthesize(scout, quant, issues).model_dump()
            print(
                f"[Strategist] ✅ synthesize() COMPLETE (fallback) ({time.time() - total_start:.2f}s)"
            )
            return result

        # 2. Build Prompt
        prompt_start = time.time()
        print("[Strategist]   📝 Building prompt...")
        user_prompt = build_synthesis_prompt(user_query, scout, quant, issues)
        print(
            f"[Strategist]   ✓ Prompt built ({time.time() - prompt_start:.2f}s) - {len(user_prompt)} chars"
        )

        # 3. LLM Inference
        try:
            llm_start = time.time()
            print("[Strategist]   🤖 Calling LLM...")

            # Build system prompt from atomic components
            system_prompt = self.prompts.build(
                "strategist-cfo",
                components=[
                    "shared/persona/vestry-core-v1",
                    "shared/rules/json-output-strict",
                    "shared/rules/safety-rails-v1",
                ],
                fallback=STRATEGIST_CFO,
            )

            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=20480,
                temperature=0.2,  # Low temperature for consistent CFO persona
                json_mode=True,
            )
            print(
                f"[Strategist]   ✓ LLM response received ({time.time() - llm_start:.2f}s) - {len(completion)} chars"
            )

            # 4. Parse and Validate
            parse_start = time.time()
            print("[Strategist]   📊 Parsing response...")
            parsed_data = self._parse_json_block(completion)

            # Strong typing validation with Pydantic
            output = StrategistOutput(
                status=parsed_data.get("status", "ok"),
                advice=parsed_data.get("advice")
                or parsed_data.get("recommendation", "Review financials."),
                assessment=Assessment(
                    cash_flow_status=parsed_data.get("assessment", {}).get(
                        "cash_flow_status", "UNKNOWN"
                    ),
                    runway_status=parsed_data.get("assessment", {}).get(
                        "runway_status", "UNKNOWN"
                    ),
                    recommendation=parsed_data.get("assessment", {}).get(
                        "recommendation", "No data."
                    ),
                ),
                tactical_options=parsed_data.get("tactical_options", []),
                scout_data=scout,
                quant_data=quant,
                data_integrity_issues=issues,
            )
            print(
                f"[Strategist]   ✓ Parsed ({time.time() - parse_start:.2f}s) - status={output.status}"
            )

            total_time = time.time() - total_start
            print(f"[Strategist] ✅ synthesize() COMPLETE ({total_time:.2f}s)")

            return output.model_dump()

        except Exception as e:
            total_time = time.time() - total_start
            print(
                f"[Strategist] ❌ Synthesis Error after {total_time:.2f}s: {type(e).__name__}: {e}"
            )
            # Return structured fallback data on error
            return self._fallback_synthesize(scout, quant, issues).model_dump()

    async def close(self):
        await self.llm.close()

    # =========================================================================
    # SDUI v3.0: Semantic Intent Synthesis
    # =========================================================================

    @observe(name="strategist_synthesize_sdui")
    async def synthesize_sdui(
        self,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
    ) -> dict[str, Any]:
        """
        SDUI v3.0: Generate semantic intent output for Presenter routing.

        Returns a dictionary with:
        - display_intent: Which Presenter to use
        - analysis_summary: One-sentence summary
        - tactical_options: List of options (if applicable)
        - data_highlights: Key metrics for UI

        This method uses a simplified prompt optimized for intent selection.
        """
        start_time = time.time()
        logger.info(
            "strategist_synthesize_sdui_start",
            query=user_query[:100] if user_query else "(empty)",
        )

        # Fast path if LLM disabled
        if not self.llm.enabled:
            logger.info("strategist_sdui_fallback", reason="llm_disabled")
            return self._fallback_synthesize_sdui(quant, user_query)

        # Build user prompt with data context
        user_prompt = self._build_sdui_user_prompt(user_query, scout, quant, issues)

        try:
            # LLM call with SDUI prompt
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": STRATEGIST_SDUI_V3},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=1024,  # Reduced from 20480 - intent output is small
                temperature=0.1,  # Very low for consistent intent selection
                json_mode=True,
            )

            # Parse response
            parsed = self._parse_json_block(completion)

            # Extract citations from Scout data
            source_citations = []
            source_urls = []
            if scout:
                # Extract structured citations if available
                structured = scout.get("structured_citations", [])
                for cite in structured[:5]:  # Limit to 5 citations
                    if isinstance(cite, dict):
                        from vestry.agents.strategist.models import Citation
                        source_citations.append(Citation(
                            id=str(cite.get("id", "")),
                            url=cite.get("url", ""),
                            source_type=cite.get("source_type", "web"),
                            text_snippet=cite.get("text_snippet", "")[:200] if cite.get("text_snippet") else "",
                        ))
                # Extract source URLs
                source_urls = scout.get("source_urls", [])[:8]  # Limit to 8 URLs

            # Validate with Pydantic
            output = StrategistOutputV2(
                display_intent=parsed.get("display_intent", "show_tactical_advice"),
                analysis_summary=parsed.get("analysis_summary", "Analysis complete."),
                detailed_analysis=parsed.get("detailed_analysis"),
                tactical_options=parsed.get("tactical_options", []),
                risk_level=parsed.get("risk_level"),
                data_highlights=parsed.get("data_highlights", {}),
                source_citations=source_citations,
                source_urls=source_urls,
            )

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                "strategist_synthesize_sdui_complete",
                display_intent=output.display_intent,
                duration_ms=duration_ms,
            )

            return output.model_dump()

        except Exception as e:
            logger.exception("strategist_synthesize_sdui_error", error=str(e))
            return self._fallback_synthesize_sdui(quant, user_query)

    def _build_sdui_user_prompt(
        self,
        user_query: str,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
    ) -> str:
        """Build compact user prompt for SDUI synthesis."""
        parts = []

        parts.append(f"## User Query\n{user_query or 'General financial overview'}")

        # Quant data summary (compact)
        if quant:
            metrics = quant.get("metrics", {})
            parts.append("## Financial Data")

            # Net worth
            if net_worth := metrics.get("net_worth"):
                if isinstance(net_worth, dict):
                    parts.append(f"- Net Worth: HKD {net_worth.get('net_worth', 0):,.0f}")
                    parts.append(f"- Total Assets: HKD {net_worth.get('total_assets', 0):,.0f}")

            # Runway
            if runway := metrics.get("survival_runway"):
                if isinstance(runway, dict):
                    parts.append(f"- Runway: {runway.get('months', 0)} months ({runway.get('status', 'N/A')})")

            # Burn rate
            if burn := metrics.get("burn_rate"):
                if isinstance(burn, dict):
                    parts.append(f"- Monthly Burn: HKD {burn.get('mean', 0):,.0f}")

            # Top expenses
            if top_expenses := metrics.get("top_expenses"):
                if top_expenses and isinstance(top_expenses, list):
                    top_3 = top_expenses[:3]
                    parts.append("- Top Expenses: " + ", ".join(
                        f"{e[0].split(':')[-1]}: {e[1]}" for e in top_3 if isinstance(e, tuple)
                    ))

        # Scout data (if relevant) - include signals and sources for grounded recommendations
        if scout:
            scout_parts = []
            
            # Summary
            if summary := scout.get("summary"):
                scout_parts.append(f"Summary: {summary[:400]}")
            
            # Signals (key insights from search)
            if signals := scout.get("signals"):
                if isinstance(signals, list) and signals:
                    scout_parts.append("Key Insights:")
                    for sig in signals[:5]:
                        if isinstance(sig, dict):
                            scout_parts.append(f"- {sig.get('headline', sig.get('text', str(sig)[:100]))}")
                        elif isinstance(sig, str):
                            scout_parts.append(f"- {sig[:100]}")
            
            # Source URLs (so LLM knows where data came from)
            if source_urls := scout.get("source_urls"):
                if isinstance(source_urls, list) and source_urls:
                    domains = [url.split("/")[2] if "://" in url else url for url in source_urls[:5]]
                    scout_parts.append(f"Sources: {', '.join(domains)}")
            
            if scout_parts:
                parts.append("## Market Intelligence (from Scout search)\n" + "\n".join(scout_parts))

        # Issues
        if issues:
            parts.append(f"## Data Issues\n- " + "\n- ".join(issues[:3]))

        return "\n\n".join(parts)

    def _fallback_synthesize_sdui(
        self,
        quant: dict[str, Any],
        user_query: str,
    ) -> dict[str, Any]:
        """Deterministic fallback for SDUI synthesis."""
        # Detect intent from query
        query_lower = user_query.lower() if user_query else ""

        display_intent = "show_tactical_advice"
        analysis_summary = "Analysis complete."
        data_highlights: dict[str, Any] = {}

        # Simple keyword matching for intent detection
        if any(kw in query_lower for kw in ["余额", "balance", "多少钱", "how much"]):
            display_intent = "show_single_metric"
            if metrics := quant.get("metrics", {}):
                if nw := metrics.get("net_worth"):
                    if isinstance(nw, dict):
                        data_highlights["total_assets"] = nw.get("total_assets", 0)
                        analysis_summary = f"Your total assets are HKD {nw.get('total_assets', 0):,.0f}."

        elif any(kw in query_lower for kw in ["支出", "expense", "花费", "spent"]):
            display_intent = "show_expense_breakdown"
            analysis_summary = "Here is your expense breakdown."

        elif any(kw in query_lower for kw in ["收入", "income", "earn", "赚"]):
            display_intent = "show_income_breakdown"
            analysis_summary = "Here is your income breakdown."

        elif any(kw in query_lower for kw in ["runway", "跑道", "能撑多久"]):
            display_intent = "show_single_metric"
            if metrics := quant.get("metrics", {}):
                if runway := metrics.get("survival_runway"):
                    if isinstance(runway, dict):
                        months = runway.get("months", 0)
                        data_highlights["runway_months"] = months
                        analysis_summary = f"Your financial runway is {months} months."

        elif any(kw in query_lower for kw in ["买", "afford", "can i", "能不能"]):
            display_intent = "show_simulation_result"
            analysis_summary = "Simulation result based on your query."

        elif any(kw in query_lower for kw in ["trend", "趋势", "变化"]):
            display_intent = "show_cashflow_trend"
            analysis_summary = "Here is your cash flow trend."

        return StrategistOutputV2(
            display_intent=display_intent,  # type: ignore
            analysis_summary=analysis_summary,
            tactical_options=[],
            risk_level=None,
            data_highlights=data_highlights,
        ).model_dump()

    def _fallback_synthesize(
        self, scout: dict, quant: dict, issues: list[str]
    ) -> StrategistOutput:
        """
        Deterministic fallback logic, must return a Pydantic object.
        """
        status = "ok"
        advice = "Review your financials."
        cf_status = "UNKNOWN"
        runway_status = "UNKNOWN"

        if "simulation" in quant:
            sim = quant["simulation"]
            sim_status = sim.get("status", "Unknown")
            runway_post = sim.get("runway_post_months", 0.0)

            if sim_status == "Safe":
                status = "ok"
                cf_status = "SAFE"
                runway_status = "HEALTHY"
                advice = f"✅ Green Light: Simulated expense is safe. Post-trip runway remains healthy at {runway_post} months."
            elif sim_status == "Warning":
                status = "warning"
                cf_status = "MANAGEABLE"
                runway_status = "TIGHT"
                advice = f"⚠️ Caution: This expense tightens your runway to {runway_post} months."
            else:
                status = "critical"
                cf_status = "STRAINED"
                runway_status = "CRITICAL"
                advice = f"🔴 High Risk: Runway drops to {runway_post} months."

        if issues:
            advice += " (Data Quality Issues Detected)"

        return StrategistOutput(
            status=status,
            advice=advice,
            assessment=Assessment(
                cash_flow_status=cf_status,
                runway_status=runway_status,
                recommendation=advice,
            ),
            tactical_options=[
                "Review expense necessity",
                "Check alternative funding sources",
            ],
            scout_data=scout,
            quant_data=quant,
            data_integrity_issues=issues,
        )

    def _parse_json_block(self, text: str) -> dict[str, Any]:
        """Parse JSON from LLM output with multiple fallback strategies."""
        if not text or not text.strip():
            print("[Strategist] Empty response from LLM")
            return {}

        # Strategy 1: Direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            print(f"[Strategist] Direct parse failed: {e}")

        # Strategy 2: Strip markdown code blocks
        clean_text = re.sub(
            r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE
        )
        try:
            return json.loads(clean_text)
        except json.JSONDecodeError as e:
            print(f"[Strategist] Clean parse failed: {e}")

        # Strategy 3: Extract JSON object with regex
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            json_str = match.group(0)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError as e:
                print(f"[Strategist] Regex extract failed: {e}")

                # Strategy 4: Try to repair truncated JSON
                repaired = self._repair_truncated_json(json_str)
                if repaired:
                    try:
                        result = json.loads(repaired)
                        print("[Strategist] JSON repair succeeded!")
                        return result
                    except json.JSONDecodeError:
                        pass

        print(
            f"[Strategist] All parse strategies failed. Raw output ({len(text)} chars):"
        )
        print(f"[Strategist] {text[:800]}...")
        return {}

    def _repair_truncated_json(self, text: str) -> str | None:
        """Attempt to repair truncated JSON by closing open brackets."""
        open_braces = text.count("{") - text.count("}")
        open_brackets = text.count("[") - text.count("]")

        if open_braces <= 0 and open_brackets <= 0:
            return None

        repaired = text.rstrip()

        # Remove trailing incomplete content
        for ending in [',"', ', "', ',"', ': "', ':"', '": "']:
            if ending in repaired:
                last_pos = repaired.rfind(ending)
                if last_pos > len(repaired) // 2:
                    repaired = repaired[:last_pos]
                    break

        # Close remaining brackets
        repaired = repaired.rstrip().rstrip(",")
        repaired += "]" * open_brackets + "}" * open_braces

        print(
            f"[Strategist] Attempted JSON repair: added {open_brackets}x']' and {open_braces}x'}}'"
        )
        return repaired
