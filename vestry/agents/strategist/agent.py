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
    ) -> StrategistOutput:
        """
        Generate synthesized advice.

        Returns:
            StrategistOutput: Strongly-typed strategic synthesis with recommendations.
        """
        total_start = time.time()
        logger.info(
            "strategist_synthesize_start",
            query=user_query[:100] if user_query else "(empty)",
            scout_keys_count=len(scout),
            quant_keys_count=len(quant),
            issues_count=len(issues),
        )

        # 1. Fast Path / Fallback
        if not self.llm.enabled:
            logger.info("strategist_synthesize_fallback", reason="llm_disabled")
            fallback_output = self._fallback_synthesize(scout, quant, issues)
            fallback_time = time.time() - total_start
            logger.info(
                "strategist_synthesize_complete",
                total_ms=int(fallback_time * 1000),
                mode="fallback",
            )
            return fallback_output

        # 2. Build Prompt
        prompt_start = time.time()
        user_prompt = build_synthesis_prompt(user_query, scout, quant, issues)
        prompt_build_time = time.time() - prompt_start
        logger.debug(
            "strategist_synthesize_prompt_built",
            prompt_build_ms=int(prompt_build_time * 1000),
            user_prompt_len=len(user_prompt),
        )

        # 3. LLM Inference
        try:
            llm_start = time.time()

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

            logger.debug(
                "strategist_synthesize_llm_start",
                system_prompt_len=len(system_prompt),
                max_tokens=20480,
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
            llm_time = time.time() - llm_start
            logger.debug(
                "strategist_synthesize_llm_complete",
                llm_ms=int(llm_time * 1000),
                response_len=len(completion),
            )

            # 4. Parse and Validate
            parse_start = time.time()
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
            parse_time = time.time() - parse_start
            total_time = time.time() - total_start

            logger.info(
                "strategist_synthesize_complete",
                total_ms=int(total_time * 1000),
                parse_ms=int(parse_time * 1000),
                status=output.status,
                advice_len=len(output.advice),
            )

            return output

        except Exception as e:
            total_time = time.time() - total_start
            logger.exception(
                "strategist_synthesize_error",
                error=str(e),
                error_type=type(e).__name__,
                total_ms=int(total_time * 1000),
                query=user_query[:100] if user_query else "(empty)",
            )
            # Return structured fallback data on error
            return self._fallback_synthesize(scout, quant, issues)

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
    ) -> StrategistOutputV2:
        """
        SDUI v3.0: Generate semantic intent output for Presenter routing.

        Returns:
            StrategistOutputV2 with:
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
            # enable_web_search=True uses xai_sdk agentic mode for inline citations
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": STRATEGIST_SDUI_V3},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=2048,
                temperature=0.1,
                json_mode=True,
                enable_web_search=True,  # Enable [[N]](url) inline citations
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

            return output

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

        # Detect currency from quant data or use default
        base_currency = "HKD"

        # Quant data summary (compact)
        if quant:
            metrics = quant.get("metrics", {})
            
            # Check for simulation data first (affordability queries)
            if "simulation" in quant:
                sim = quant["simulation"]
                base_currency = sim.get("expense_currency", "HKD")
                parts.append("## Financial Simulation Results")
                parts.append(f"**VERDICT: {sim.get('status', 'Unknown')}**")
                parts.append(f"- Current Assets: {base_currency} {sim.get('liquid_assets_pre', 0):,.0f}")
                parts.append(f"- Post-Expense Assets: {base_currency} {sim.get('liquid_assets_post', 0):,.0f}")
                parts.append(f"- Current Runway: {sim.get('runway_pre_months', 0)} months")
                parts.append(f"- Post-Expense Runway: {sim.get('runway_post_months', 0)} months")
                if expense := sim.get("expense_buffered_hkd"):
                    parts.append(f"- Expense Amount: {base_currency} {expense:,.0f}")
                
                # === NEW: Risk Assessment Data (v2.0) ===
                if risk := quant.get("risk_assessment"):
                    if isinstance(risk, dict):
                        parts.append("\n### 📊 Risk Assessment (Quant Engine)")
                        parts.append(f"**RECOMMENDATION: {risk.get('recommendation', 'Unknown')}**")
                        parts.append(f"- Concentration Ratio: {risk.get('concentration_ratio', 0)*100:.1f}% of net worth ({risk.get('concentration_risk_level', 'Unknown')} risk)")
                        parts.append(f"- Opportunity Cost (10yr): {base_currency} {risk.get('opportunity_cost_10yr', 0):,.0f}")
                        parts.append(f"- Emergency Fund After: {risk.get('liquidity_coverage_post', 0):.1f} months ({risk.get('emergency_fund_status', 'Unknown')})")
                        parts.append(f"- Net Worth: {base_currency} {risk.get('net_worth', 0):,.0f}")
                        
                        if success_impact := risk.get("success_rate_impact"):
                            parts.append(f"- 5-Year Survival Impact: {success_impact:+.1f}%")
                        
                        # Bull factors (reasons TO buy)
                        if bull := risk.get("bull_factors"):
                            if isinstance(bull, list) and bull:
                                parts.append("\n**✅ Bull Case (Reasons TO Buy):**")
                                for factor in bull:
                                    parts.append(f"- {factor}")
                        
                        # Bear factors (reasons NOT TO buy)
                        if bear := risk.get("bear_factors"):
                            if isinstance(bear, list) and bear:
                                parts.append("\n**❌ Bear Case (Reasons NOT TO Buy):**")
                                for factor in bear:
                                    parts.append(f"- {factor}")
                        
                        parts.append("")
                        parts.append("**CRITICAL**: Use the Bull/Bear factors above to provide a balanced analysis. Do NOT just say 'Yes you can afford it'. Explain the trade-offs.")
                else:
                    parts.append("")
                    parts.append("**CRITICAL**: If VERDICT is 'Safe', your analysis_summary MUST state that the expense is affordable. If VERDICT is 'Warning' or 'Critical', state the risk clearly.")
            else:
                # Regular metrics (non-simulation)
                parts.append("## Financial Data")

                # Net worth
                if net_worth := metrics.get("net_worth"):
                    if isinstance(net_worth, dict):
                        base_currency = net_worth.get("base_currency", base_currency)
                        parts.append(f"- Net Worth: {base_currency} {net_worth.get('net_worth', 0):,.0f}")
                        parts.append(f"- Total Assets: {base_currency} {net_worth.get('total_assets', 0):,.0f}")
                        parts.append(f"- Total Liabilities: {base_currency} {net_worth.get('total_liabilities', 0):,.0f}")
                        
                        # Financial Structure Analysis (Dynamic profile detection)
                        if financial_structure := net_worth.get("financial_structure"):
                            if isinstance(financial_structure, dict):
                                parts.append("\n### Financial Structure Analysis")
                                parts.append(f"- **Operational Net Worth** (excl. mortgage): {base_currency} {financial_structure.get('operational_net_worth', 0):,.0f}")
                                parts.append(f"- **Liquidity Coverage**: {financial_structure.get('liquidity_coverage_months', 0):.1f} months")
                                parts.append(f"- **Debt Quality Score**: {financial_structure.get('debt_quality_score', 0):.1f}/100")
                                parts.append(f"- **Mortgage Debt**: {base_currency} {financial_structure.get('mortgage_debt', 0):,.0f}")
                                parts.append(f"- **Other Debt**: {base_currency} {financial_structure.get('other_debt', 0):,.0f}")
                                parts.append(f"- **Liquid Assets**: {base_currency} {financial_structure.get('liquid_assets', 0):,.0f}")
                                
                                # Diagnosis tags
                                if tags := financial_structure.get("diagnosis_tags"):
                                    if isinstance(tags, list) and tags:
                                        parts.append(f"- **Profile Tags**: {', '.join(tags)}")
                                        
                                # Dynamic financial profile context
                                fin_profile = financial_structure.get("financial_profile")
                                if fin_profile and isinstance(fin_profile, dict):
                                    profile_type = fin_profile.get("profile_type", "balanced_financials")
                                    confidence = fin_profile.get("confidence", 0)
                                    opt_focus = fin_profile.get("optimization_focus", [])
                                    
                                    parts.append(f"\n**📊 Financial Profile**: {profile_type} (confidence: {confidence:.0%})")
                                    if opt_focus:
                                        parts.append(f"**Optimization Focus**: {', '.join(opt_focus)}")
                                
                                # Contextual interpretation based on actual indicators
                                net_worth_val = net_worth.get("net_worth", 0)
                                operational_nw = financial_structure.get("operational_net_worth", 0)
                                if net_worth_val < 0 and operational_nw > 0:
                                    parts.append("\n**⚠️ INTERPRETATION NOTE**:")
                                    parts.append("Net worth is negative but operational capital is positive.")
                                    parts.append("This is typically due to mortgage leverage, NOT poor financial health.")
                                    parts.append(f"Focus on operational net worth ({base_currency} {operational_nw:,.0f}) as the relevant metric.")

                # Runway
                if runway := metrics.get("survival_runway"):
                    if isinstance(runway, dict):
                        parts.append(f"- Runway: {runway.get('months', 0)} months ({runway.get('status', 'N/A')})")

                # Burn rate
                if burn := metrics.get("burn_rate"):
                    if isinstance(burn, dict):
                        parts.append(f"- Monthly Burn: {base_currency} {burn.get('mean', 0):,.0f}")

                # Historical Drawdown Analysis (New engine integration)
                if drawdown := metrics.get("historical_drawdown"):
                    if isinstance(drawdown, dict):
                        scenario = drawdown.get("scenario_id", "crisis")
                        loss_pct = drawdown.get("peak_to_trough_loss_pct", 0) * 100
                        loss_amt = drawdown.get("peak_to_trough_loss_amount", 0)
                        evap_amt = drawdown.get("liquidity_evaporated_amount", 0)
                        
                        parts.append("\n### 📉 Historical Crisis Simulation")
                        parts.append(f"**Scenario**: {scenario}")
                        parts.append(f"- **Estimated Portfolio Loss**: {loss_pct:.1f}% ({base_currency} {loss_amt:,.0f})")
                        parts.append(f"- **Liquidity Impact**: {base_currency} {evap_amt:,.0f} evaporated in worst month")
                        parts.append(f"- **Recovery Estimate**: {drawdown.get('months_to_recover', 'Unknown')} months")
                        
                        parts.append("\n**⚠️ INTERPRETATION NOTE (Crisis Analysis)**:")
                        parts.append(f"In a {scenario}-style event, your liquid assets would drop significantly.")
                        parts.append(f"Ensure you have enough cash buffer to survive {drawdown.get('scenario_duration_months', 3)} months of extreme volatility.")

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
            
            # Summary - pass full content to preserve inline citations [[N]](url)
            if summary := scout.get("summary"):
                # Preserve citations by not truncating too aggressively
                # x.ai agentic mode returns ~5000 chars with inline citations
                scout_parts.append(f"Summary: {summary[:3000]}")
            
            # Signals (key insights from search)
            if signals := scout.get("signals"):
                if isinstance(signals, list) and signals:
                    scout_parts.append("Key Insights:")
                    for sig in signals[:5]:
                        if isinstance(sig, dict):
                            scout_parts.append(f"- {sig.get('headline', sig.get('text', str(sig)[:100]))}")
                        elif isinstance(sig, str):
                            scout_parts.append(f"- {sig[:100]}")
            
            # Source URLs (provide full URLs so LLM can cite them using [[N]](url) format)
            if source_urls := scout.get("source_urls"):
                if isinstance(source_urls, list) and source_urls:
                    scout_parts.append("\n### Available Sources (use [[N]](url) to cite)")
                    for i, url in enumerate(source_urls[:10], 1):
                        # Extract domain for readability
                        domain = url.split("/")[2] if "://" in url else url[:50]
                        scout_parts.append(f"[{i}] {domain}: {url}")
            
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
    ) -> StrategistOutputV2:
        """Deterministic fallback for SDUI synthesis."""
        # Detect intent from query
        query_lower = user_query.lower() if user_query else ""

        display_intent = "show_tactical_advice"
        analysis_summary = "Analysis complete."
        data_highlights: dict[str, Any] = {}

        # Detect currency from quant data
        base_currency = "HKD"
        if "simulation" in quant:
            sim = quant.get("simulation", {})
            base_currency = sim.get("expense_currency", "HKD")
        elif "metrics" in quant:
            metrics = quant.get("metrics", {})
            net_worth = metrics.get("net_worth", {})
            if isinstance(net_worth, dict):
                base_currency = net_worth.get("base_currency", "HKD")

        # Simple keyword matching for intent detection
        # Note: Use citation format [[Label:Value:source]] for all numbers
        if any(kw in query_lower for kw in ["余额", "balance", "多少钱", "how much"]):
            display_intent = "show_single_metric"
            if metrics := quant.get("metrics", {}):
                if nw := metrics.get("net_worth"):
                    if isinstance(nw, dict):
                        total_assets = nw.get("total_assets", 0)
                        data_highlights["total_assets"] = total_assets
                        analysis_summary = f"Your total assets are [[Assets:{base_currency} {total_assets:,.0f}:quant]]."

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
                        analysis_summary = f"Your financial runway is [[Runway:{months:.1f} months:quant]]."
        
        # Handle simulation results (affordability queries)
        if "simulation" in quant:
            sim = quant["simulation"]
            display_intent = "show_simulation_result"
            status = sim.get("status", "Unknown")
            expense = sim.get("expense_buffered_hkd", sim.get("expense_original", 0))
            runway_before = sim.get("runway_pre_months", 0)
            runway_after = sim.get("runway_post_months", 0)
            base_currency = sim.get("expense_currency", "HKD")
            
            data_highlights = {
                "expense": expense,
                "runway_after": runway_after,
                "assets_before": sim.get("liquid_assets_pre", 0),
                "assets_after": sim.get("liquid_assets_post", 0),
            }
            
            # Generate analysis_summary with citation format
            # Note: expense and runway_before are raw data (quant)
            # runway_after is calculated/derived (calc)
            expense_cite = f"[[Expense:{base_currency} {expense:,.0f}:quant]]"
            runway_before_cite = f"[[Runway Pre:{runway_before:.1f} months:quant]]"
            runway_after_cite = f"[[Runway Post:{runway_after:.1f} months:calc]]"
            
            if status == "Safe":
                analysis_summary = f"Yes, you can afford this expense ({expense_cite}). Your runway reduces from {runway_before_cite} to {runway_after_cite}."
            elif status == "Warning":
                analysis_summary = f"This expense ({expense_cite}) will reduce your runway from {runway_before_cite} to {runway_after_cite}. Proceed with caution."
            elif status == "Critical":
                analysis_summary = f"This expense ({expense_cite}) would leave you with only {runway_after_cite} runway. High risk."
            elif status == "Bankrupt":
                analysis_summary = f"You cannot afford this expense ({expense_cite}). Insufficient assets."
            else:
                analysis_summary = f"Simulation shows {expense_cite} expense would leave {runway_after_cite} runway."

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
        )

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
            logger.warning("strategist_parse_json_empty_response")
            return {}

        # Strategy 1: Direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            logger.debug(
                "strategist_parse_json_direct_failed",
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
                "strategist_parse_json_clean_failed",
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
                    "strategist_parse_json_regex_failed",
                    error=str(e),
                    strategy="regex_extract",
                )

                # Strategy 4: Try to repair truncated JSON
                repaired = self._repair_truncated_json(json_str)
                if repaired:
                    try:
                        result = json.loads(repaired)
                        logger.info("strategist_parse_json_repaired", strategy="truncation_repair")
                        return result
                    except json.JSONDecodeError:
                        logger.debug(
                            "strategist_parse_json_repair_failed",
                            strategy="truncation_repair",
                        )

        logger.warning(
            "strategist_parse_json_all_strategies_failed",
            response_len=len(text),
            response_preview=text[:200],
        )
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

        logger.debug(
            "strategist_repair_truncated_json",
            added_brackets=open_brackets,
            added_braces=open_braces,
        )
        return repaired
