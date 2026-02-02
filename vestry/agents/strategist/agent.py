"""
agents/strategist/agent.py
StrategistAgent: CFO Orchestrator.
Aggregates Scout, Guardian, Quant outputs, generates advice via LLM with Pydantic validation.

v4.0 Architecture (Intent-Driven):
- synthesize() accepts output_schema from taxonomy
- Generates content only, no UI routing decisions
- Returns StrategistOutput (content-focused)
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from langfuse import observe

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.logging import get_logger
from vestry.presentation.schemas.contracts import ResponseType

from .models import Citation, StrategistOutput
from .modes import get_output_mode

logger = get_logger(__name__)


class StrategistAgent:
    def __init__(self):
        self.llm = AsyncLLMClient()

    @observe(name="strategist_synthesize")
    async def synthesize(
        self,
        scout: dict[str, Any] | None,
        quant: dict[str, Any],
        output_schema: ResponseType,
        issues: list[str],
        user_query: str = "",
        memory_context: Any | None = None,
    ) -> StrategistOutput:
        """
        Generate synthesized analysis content based on output_schema.

        v4.0 Architecture:
        - output_schema determines what KIND of content to generate
        - No display_intent - UI routing is handled by taxonomy
        - Returns content-focused StrategistOutput

        v5.1 Memory Integration:
        - memory_context provides conversation history for follow-up handling
        - Enables contextual responses based on previous interactions

        Args:
            scout: Scout search results (may be None if scout not required)
            quant: Quant financial data
            output_schema: ResponseType from taxonomy determining content structure
            issues: Data integrity issues from Guardian
            user_query: Original user query
            memory_context: MemoryContext with conversation history (optional)

        Returns:
            StrategistOutput: Content for Presenter to render
        """
        start_time = time.time()
        logger.info(
            "strategist_synthesize_start",
            query=user_query[:100] if user_query else "(empty)",
            output_schema=output_schema.value,
            scout_available=scout is not None,
            quant_keys_count=len(quant),
        )

        # Fast path if LLM disabled
        if not self.llm.enabled:
            logger.info("strategist_fallback", reason="llm_disabled")
            return self._fallback_synthesize(quant, user_query, output_schema)

        # Build user prompt with data context and memory
        user_prompt = self._build_user_prompt(user_query, scout or {}, quant, issues, output_schema, memory_context)

        try:
            # Build system prompt with output schema instructions
            system_prompt = self._build_system_prompt(output_schema)

            # LLM call
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=4096,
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
                structured = scout.get("structured_citations", [])
                for cite in structured[:5]:
                    if isinstance(cite, dict):
                        source_citations.append(Citation(
                            id=str(cite.get("id", "")),
                            url=cite.get("url", ""),
                            source_type=cite.get("source_type", "web"),
                            text_snippet=cite.get("text_snippet", "")[:200] if cite.get("text_snippet") else "",
                        ))
                source_urls = scout.get("source_urls", [])[:8]

            # Validate with Pydantic
            # Use `or` fallback to handle explicit null values from LLM
            output = StrategistOutput(
                analysis_summary=parsed.get("analysis_summary") or "Analysis complete.",
                detailed_analysis=parsed.get("detailed_analysis"),
                tactical_options=parsed.get("tactical_options") or [],
                risk_level=parsed.get("risk_level"),
                data_highlights=parsed.get("data_highlights") or {},
                source_citations=source_citations,
                source_urls=source_urls,
            )

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                "strategist_synthesize_complete",
                output_schema=output_schema.value,
                duration_ms=duration_ms,
                has_detailed_analysis=output.detailed_analysis is not None,
            )

            return output

        except Exception as e:
            logger.exception("strategist_synthesize_error", error=str(e))
            return self._fallback_synthesize(quant, user_query, output_schema)

    async def close(self):
        await self.llm.close()

    # =========================================================================
    # Prompt Building
    # =========================================================================

    def _build_system_prompt(self, output_schema: ResponseType) -> str:
        """Build system prompt with output schema specific instructions."""
        base_prompt = """You are Vestry Strategist, a Virtual CFO.

## Identity & Tone
- **Role**: You provide high-level financial strategy and risk assessment.
- **Tone**: "Quiet Luxury" - Professional, cold, mathematically grounded, and conservative.
- **Strict Rule**: NEVER use Emojis. Use professional financial terminology.

## Task: Financial Synthesis
Synthesize the provided data into a cohesive JSON response.
The output format has been pre-determined by the system.
You ONLY need to generate the content, NOT decide what UI to show.

## Inline Citation System (CRITICAL - STRICT FORMAT)

**IMPORTANT: Use ACTUAL values from the Financial Data section below. NEVER copy example placeholder values.**

### WHAT TO CITE (Only NUMERIC values):
- ✅ Money amounts: `[[Assets:{actual_amount}:quant]]`
- ✅ Time periods: `[[Runway:{actual_months} months:quant]]`
- ✅ Percentages: `[[S&P 500 YTD:{actual_percent}%:scout]]`
- ✅ Scores/ratios: `[[Debt Score:{actual_score}/100:quant]]`

### WHAT NOT TO CITE (Plain text - NEVER use citation format):
- ❌ Descriptive text: "strong liquidity" (NOT `[[strong liquidity:quant]]`)
- ❌ Non-numeric concepts: "healthy debt metrics" (NOT `[[healthy debt metrics:quant]]`)
- ❌ Parenthetical notes: "(source: HKD100000)" - WRONG! Use `[[Amount:HKD {amount}:quant]]`
- ❌ Bare source references: Just write plain text, don't cite non-numbers

### Citation Format: `[[label:value:source]]`

**Structure (ALL 3 PARTS REQUIRED):**
- `label`: What the value represents (e.g., "Net Worth", "Runway", "Amount")
- `value`: The actual NUMBER from the data (use values from Financial Data section)
- `source`: MUST be exactly one of: `quant`, `calc`, `scout` (lowercase)

### Source Types:
| Source | When to Use | Label Examples |
|--------|-------------|----------------|
| `quant` | Raw data from user's ledger | Net Worth, Assets, Liabilities, Runway, Burn Rate |
| `calc` | Values YOU calculate/derive | Opportunity Cost, Post-Expense, % Change, Projection |
| `scout` | Data from market/web search | Price, Rate, Market Value |

### Format Examples (use actual data values, not these placeholders):
- `[[Net Worth:HKD {net_worth}:quant]]` - raw ledger data
- `[[Runway:{months} months:quant]]` - raw ledger metric
- `[[Opportunity Cost:HKD {cost}:calc]]` - calculated value
- `[[Post-Expense Assets:HKD {assets}:calc]]` - derived calculation
- `[[Price:HKD {price}:scout]]` - product price from web

### ❌ WRONG - DO NOT USE:
- `[[HKD 1.23M:quant]]` - MISSING label
- `[[112:scout]]` - MISSING label (should be `[[Article Number:112:scout]]`)
- `(source: HKD100000)` - WRONG format! Use `[[Amount:HKD 100,000:quant]]`
- `[[strong liquidity:quant]]` - NOT numeric, don't cite
- `[1]` - bare citations not allowed inline

## Web Source Citations

When citing web sources with URLs, use: `[[N]](url)`
Example: "The iPhone 16 Pro is priced at [[Price:HKD 8,599:scout]][[1]](https://www.apple.com/shop/buy-iphone)"

"""
        # Add output schema specific instructions
        schema_instructions = get_output_mode(output_schema).instructions
        
        output_structure = """
## Output Structure (JSON)
{
  "analysis_summary": "Executive summary with [[label:value:source]] citations",
  "detailed_analysis": "CFO Memo with markdown sections (see format below)",
  "tactical_options": ["Option 1", "Option 2"],
  "risk_level": "low" | "medium" | "high" | null,
  "data_highlights": {"key": "value"}
}

## detailed_analysis Markdown Format (CRITICAL)

When detailed_analysis is required, use this EXACT structure:

```
**I. Strategic Context**
Your portfolio exhibits [analysis with [[citations]]]. The proposed [context].

**II. Decision Rationale (Bull Case)**
[Positive factors with [[citations]]]. Post-transaction runway [analysis].

**III. Risk Analysis (Bear Case)**
[Risk factors with [[citations]]]. The opportunity cost [analysis].

**IV. CFO Verdict**
[Clear recommendation based on analysis].
```

RULES for detailed_analysis:
1. Each section header (**I.**, **II.**, etc.) MUST be on its own line
2. Each section MUST have 2-4 substantive sentences with [[citations]]
3. Use \\n\\n to separate sections (double newline)
4. Never leave a section empty or with just one generic sentence

**REMINDER**: Every number MUST use `[[label:value:source]]` format. No exceptions.

Output ONLY valid JSON, no markdown wrapper.
"""
        
        return base_prompt + schema_instructions + output_structure

    def _build_user_prompt(
        self,
        user_query: str,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        output_schema: ResponseType,
        memory_context: Any | None = None,
    ) -> str:
        """Build compact user prompt for synthesis."""
        parts = []

        # Add conversation history first for context
        if memory_context is not None and hasattr(memory_context, 'to_prompt_context') and not memory_context.is_empty:
            parts.append("## Conversation History")
            parts.append(memory_context.to_prompt_context())
            parts.append("\nUse this context to understand follow-up questions and provide contextual responses.")

        parts.append(f"## User Query\n{user_query or 'General financial overview'}")
        parts.append(f"## Output Schema: {output_schema.value}")

        # Detect currency from quant data
        base_currency = "HKD"

        # Quant data summary
        if quant:
            metrics = quant.get("metrics", {})
            meta = quant.get("meta", {})
            query_type = meta.get("query_type", "")

            # Handle light report query types (expense_breakdown, income_breakdown, balance, cashflow)
            if query_type == "expense_breakdown":
                period = meta.get("period", "last_month")
                total_expense = meta.get("total_expense", 0)
                top_expenses = metrics.get("top_expenses", [])
                parts.append("## Expense Data")
                parts.append(f"**Period: {period}**")
                parts.append(f"**Total Expense: {base_currency} {total_expense:,.0f}**")
                if top_expenses:
                    parts.append("\n### Top Categories:")
                    for name, amount in top_expenses[:10]:
                        parts.append(f"- {name}: {amount}")
            elif query_type == "income_breakdown":
                period = meta.get("period", "last_month")
                total_income = meta.get("total_income", 0)
                income_summary = metrics.get("income_summary", [])
                parts.append("## Income Data")
                parts.append(f"**Period: {period}**")
                parts.append(f"**Total Income: {base_currency} {total_income:,.0f}**")
                if income_summary:
                    parts.append("\n### Income Sources:")
                    for name, amount in income_summary[:10]:
                        parts.append(f"- {name}: {amount}")
            elif query_type == "balance":
                net_worth = metrics.get("net_worth")
                if net_worth and isinstance(net_worth, dict):
                    base_currency = net_worth.get("base_currency", base_currency)
                    parts.append("## Balance Summary")
                    parts.append(f"- Net Worth: {base_currency} {net_worth.get('net_worth', 0):,.0f}")
                    parts.append(f"- Total Assets: {base_currency} {net_worth.get('total_assets', 0):,.0f}")
                    parts.append(f"- Total Liabilities: {base_currency} {net_worth.get('total_liabilities', 0):,.0f}")
                    if fs := net_worth.get("financial_structure"):
                        parts.append(f"- Liquid Assets: {base_currency} {fs.get('liquid_assets', 0):,.0f}")
            elif query_type == "cashflow":
                months = meta.get("months", 6)
                cash_flow = metrics.get("cash_flow", [])
                parts.append(f"## Cash Flow Data (Last {months} months)")
                if cash_flow:
                    total_income = sum(cf.get("income", 0) if isinstance(cf, dict) else cf.income for cf in cash_flow)
                    total_expense = sum(cf.get("expense", 0) if isinstance(cf, dict) else cf.expense for cf in cash_flow)
                    total_net = sum(cf.get("net", 0) if isinstance(cf, dict) else cf.net for cf in cash_flow)
                    parts.append(f"- Total Income: {base_currency} {total_income:,.0f}")
                    parts.append(f"- Total Expense: {base_currency} {total_expense:,.0f}")
                    parts.append(f"- Net Flow: {base_currency} {total_net:,.0f}")
                    avg_burn = abs(total_net / len(cash_flow)) if total_net < 0 else 0
                    if avg_burn > 0:
                        parts.append(f"- Avg Monthly Burn: {base_currency} {avg_burn:,.0f}")
            # Check for simulation data (affordability queries)
            elif "simulation" in quant:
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
                
                # Risk Assessment Data
                if risk := quant.get("risk_assessment"):
                    if isinstance(risk, dict):
                        parts.append("\n### Risk Assessment (Quant Engine)")
                        parts.append(f"**RECOMMENDATION: {risk.get('recommendation', 'Unknown')}**")
                        parts.append(f"- Concentration Ratio: {risk.get('concentration_ratio', 0)*100:.1f}%")
                        parts.append(f"- Opportunity Cost (10yr): {base_currency} {risk.get('opportunity_cost_10yr', 0):,.0f}")
                        parts.append(f"- Emergency Fund After: {risk.get('liquidity_coverage_post', 0):.1f} months")
                        
                        if bull := risk.get("bull_factors"):
                            if isinstance(bull, list) and bull:
                                parts.append("\n**Bull Case:**")
                                for factor in bull:
                                    parts.append(f"- {factor}")
                        
                        if bear := risk.get("bear_factors"):
                            if isinstance(bear, list) and bear:
                                parts.append("\n**Bear Case:**")
                                for factor in bear:
                                    parts.append(f"- {factor}")
            else:
                # Regular metrics
                parts.append("## Financial Data")

                if net_worth := metrics.get("net_worth"):
                    if isinstance(net_worth, dict):
                        base_currency = net_worth.get("base_currency", base_currency)
                        parts.append(f"- Net Worth: {base_currency} {net_worth.get('net_worth', 0):,.0f}")
                        parts.append(f"- Total Assets: {base_currency} {net_worth.get('total_assets', 0):,.0f}")
                        parts.append(f"- Total Liabilities: {base_currency} {net_worth.get('total_liabilities', 0):,.0f}")
                        
                        if financial_structure := net_worth.get("financial_structure"):
                            if isinstance(financial_structure, dict):
                                parts.append("\n### Financial Structure")
                                parts.append(f"- Operational Net Worth: {base_currency} {financial_structure.get('operational_net_worth', 0):,.0f}")
                                parts.append(f"- Liquidity Coverage: {financial_structure.get('liquidity_coverage_months', 0):.1f} months")
                                parts.append(f"- Debt Quality Score: {financial_structure.get('debt_quality_score', 0):.1f}/100")

                if runway := metrics.get("survival_runway"):
                    if isinstance(runway, dict):
                        parts.append(f"- Runway: {runway.get('months', 0)} months ({runway.get('status', 'N/A')})")

                if burn := metrics.get("burn_rate"):
                    if isinstance(burn, dict):
                        parts.append(f"- Monthly Burn: {base_currency} {burn.get('mean', 0):,.0f}")

        # Scout data
        if scout:
            scout_parts = []
            
            if summary := scout.get("summary"):
                scout_parts.append(f"Summary: {summary[:3000]}")
            
            if signals := scout.get("signals"):
                if isinstance(signals, list) and signals:
                    scout_parts.append("Key Insights:")
                    for sig in signals[:5]:
                        if isinstance(sig, dict):
                            scout_parts.append(f"- {sig.get('headline', sig.get('text', str(sig)[:100]))}")
                        elif isinstance(sig, str):
                            scout_parts.append(f"- {sig[:100]}")
            
            if source_urls := scout.get("source_urls"):
                if isinstance(source_urls, list) and source_urls:
                    scout_parts.append("\n### Available Sources")
                    for i, url in enumerate(source_urls[:10], 1):
                        domain = url.split("/")[2] if "://" in url else url[:50]
                        scout_parts.append(f"[{i}] {domain}: {url}")
            
            if scout_parts:
                parts.append("## Market Intelligence\n" + "\n".join(scout_parts))

        if issues:
            parts.append(f"## Data Issues\n- " + "\n- ".join(issues[:3]))

        return "\n\n".join(parts)

    def _fallback_synthesize(
        self,
        quant: dict[str, Any],
        user_query: str,
        output_schema: ResponseType,
    ) -> StrategistOutput:
        """Deterministic fallback for synthesis when LLM is unavailable."""
        query_lower = user_query.lower() if user_query else ""
        
        analysis_summary = "Analysis complete."
        detailed_analysis = None
        tactical_options: list[str] = []
        risk_level = None
        data_highlights: dict[str, Any] = {}

        base_currency = "HKD"
        meta = quant.get("meta", {})
        query_type = meta.get("query_type", "")

        if "simulation" in quant:
            sim = quant.get("simulation", {})
            base_currency = sim.get("expense_currency", "HKD")
        elif "metrics" in quant:
            metrics = quant.get("metrics", {})
            net_worth = metrics.get("net_worth", {})
            if isinstance(net_worth, dict):
                base_currency = net_worth.get("base_currency", "HKD")

        # Handle light report query types first
        if query_type == "expense_breakdown":
            period = meta.get("period", "last_month")
            total_expense = meta.get("total_expense", 0)
            metrics = quant.get("metrics", {})
            top_expenses = metrics.get("top_expenses", [])
            
            data_highlights = {
                "total_expense": total_expense,
                "period": period,
                "top_categories": top_expenses[:5] if top_expenses else [],
            }
            
            expense_cite = f"[[Total Expense:{base_currency} {total_expense:,.0f}:quant]]"
            if top_expenses:
                top_cat = top_expenses[0][0] if top_expenses else "Unknown"
                analysis_summary = f"Your total expense for {period} was {expense_cite}. Top category: {top_cat}."
            else:
                analysis_summary = f"Your total expense for {period} was {expense_cite}."

        elif query_type == "income_breakdown":
            period = meta.get("period", "last_month")
            total_income = meta.get("total_income", 0)
            metrics = quant.get("metrics", {})
            income_summary = metrics.get("income_summary", [])
            
            data_highlights = {
                "total_income": total_income,
                "period": period,
                "income_sources": income_summary[:5] if income_summary else [],
            }
            
            income_cite = f"[[Total Income:{base_currency} {total_income:,.0f}:quant]]"
            analysis_summary = f"Your total income for {period} was {income_cite}."

        elif query_type == "balance":
            metrics = quant.get("metrics", {})
            net_worth = metrics.get("net_worth", {})
            if isinstance(net_worth, dict):
                nw_val = net_worth.get("net_worth", 0)
                assets = net_worth.get("total_assets", 0)
                liab = net_worth.get("total_liabilities", 0)
                data_highlights = {
                    "net_worth": nw_val,
                    "total_assets": assets,
                    "total_liabilities": liab,
                }
                analysis_summary = f"Your net worth is [[Net Worth:{base_currency} {nw_val:,.0f}:quant]] (Assets: {base_currency} {assets:,.0f}, Liabilities: {base_currency} {liab:,.0f})."

        elif query_type == "cashflow":
            months = meta.get("months", 6)
            metrics = quant.get("metrics", {})
            cash_flow = metrics.get("cash_flow", [])
            if cash_flow:
                total_net = sum(cf.get("net", 0) if isinstance(cf, dict) else cf.net for cf in cash_flow)
                avg_net = total_net / len(cash_flow)
                data_highlights = {
                    "months": months,
                    "total_net_flow": total_net,
                    "avg_monthly_net": avg_net,
                }
                net_cite = f"[[Net Flow:{base_currency} {total_net:,.0f}:quant]]"
                analysis_summary = f"Your cash flow over the last {months} months shows a net of {net_cite}."

        # Handle simulation results
        elif "simulation" in quant:
            sim = quant["simulation"]
            status = sim.get("status", "Unknown")
            expense = sim.get("expense_buffered_hkd", sim.get("expense_original", 0))
            runway_before = sim.get("runway_pre_months", 0)
            runway_after = sim.get("runway_post_months", 0)
            
            data_highlights = {
                "expense": expense,
                "runway_after": runway_after,
                "assets_before": sim.get("liquid_assets_pre", 0),
                "assets_after": sim.get("liquid_assets_post", 0),
            }
            
            expense_cite = f"[[Expense:{base_currency} {expense:,.0f}:quant]]"
            runway_before_cite = f"[[Runway Pre:{runway_before:.1f} months:quant]]"
            runway_after_cite = f"[[Runway Post:{runway_after:.1f} months:calc]]"
            
            if status == "Safe":
                analysis_summary = f"Yes, you can afford this expense ({expense_cite}). Your runway reduces from {runway_before_cite} to {runway_after_cite}."
                risk_level = "low"
            elif status == "Warning":
                analysis_summary = f"This expense ({expense_cite}) will reduce your runway from {runway_before_cite} to {runway_after_cite}. Proceed with caution."
                risk_level = "medium"
            elif status == "Critical":
                analysis_summary = f"This expense ({expense_cite}) would leave you with only {runway_after_cite} runway. High risk."
                risk_level = "high"
            else:
                analysis_summary = f"Simulation shows {expense_cite} expense would leave {runway_after_cite} runway."
                risk_level = "high"
            
            tactical_options = [
                "Review expense necessity",
                "Consider alternative funding sources",
                "Defer purchase if runway is tight",
            ]

        # Handle simple queries
        elif any(kw in query_lower for kw in ["余额", "balance", "多少钱", "how much"]):
            if metrics := quant.get("metrics", {}):
                if nw := metrics.get("net_worth"):
                    if isinstance(nw, dict):
                        total_assets = nw.get("total_assets", 0)
                        data_highlights["total_assets"] = total_assets
                        analysis_summary = f"Your total assets are [[Assets:{base_currency} {total_assets:,.0f}:quant]]."

        elif any(kw in query_lower for kw in ["runway", "跑道", "能撑多久"]):
            if metrics := quant.get("metrics", {}):
                if runway := metrics.get("survival_runway"):
                    if isinstance(runway, dict):
                        months = runway.get("months", 0)
                        data_highlights["runway_months"] = months
                        analysis_summary = f"Your financial runway is [[Runway:{months:.1f} months:quant]]."

        return StrategistOutput(
            analysis_summary=analysis_summary,
            detailed_analysis=detailed_analysis,
            tactical_options=tactical_options,
            risk_level=risk_level,
            data_highlights=data_highlights,
        )

    # =========================================================================
    # JSON Parsing Utilities
    # =========================================================================

    def _parse_json_block(self, text: str) -> dict[str, Any]:
        """Parse JSON from LLM output with multiple fallback strategies."""
        if not text or not text.strip():
            logger.warning("strategist_parse_json_empty_response")
            return {}

        # Strategy 1: Direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Strategy 2: Strip markdown code blocks
        clean_text = re.sub(
            r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE
        )
        try:
            return json.loads(clean_text)
        except json.JSONDecodeError:
            pass

        # Strategy 3: Extract JSON object with regex
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            json_str = match.group(0)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                # Strategy 4: Try to repair truncated JSON
                repaired = self._repair_truncated_json(json_str)
                if repaired:
                    try:
                        result = json.loads(repaired)
                        logger.info("strategist_parse_json_repaired")
                        return result
                    except json.JSONDecodeError:
                        pass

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

        for ending in [',"', ', "', ',"', ': "', ':"', '": "']:
            if ending in repaired:
                last_pos = repaired.rfind(ending)
                if last_pos > len(repaired) // 2:
                    repaired = repaired[:last_pos]
                    break

        repaired = repaired.rstrip().rstrip(",")
        repaired += "]" * open_brackets + "}" * open_braces

        return repaired
