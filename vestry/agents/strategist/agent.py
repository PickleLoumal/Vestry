"""
agents/strategist/agent.py
StrategistAgent: CFO Orchestrator.
Aggregates Scout, Guardian, Quant outputs, generates advice via LLM with Pydantic validation.

v5.0 Architecture (Markdown-First):
- synthesize() returns markdown content only
- Optional CFO knowledge injection
- No UI routing decisions in this layer
"""

from __future__ import annotations

import time
from typing import Any

from langfuse import observe

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger

from .models import Citation, StrategistOutput

logger = get_logger(__name__)


class StrategistAgent:
    def __init__(self):
        self.llm = AsyncLLMClient()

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

        v5.0 Architecture:
        - Markdown-first output (no SDUI schema)
        - Optional CFO knowledge injected via RAG

        v5.1 Memory Integration:
        - memory_context provides conversation history for follow-up handling
        - Enables contextual responses based on previous interactions

        Args:
            scout: Scout search results (may be None if scout not required)
            quant: Quant financial data
            issues: Data integrity issues from Guardian
            user_query: Original user query
            memory_context: MemoryContext with conversation history (optional)
            cfo_knowledge: Retrieved CFO knowledge entries (optional).

        Returns:
            StrategistOutput: Markdown response for frontend rendering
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
            return self._fallback_synthesize(quant, user_query)

        # Build user prompt with data context and memory
        user_prompt = self._build_user_prompt(
            user_query, scout or {}, quant, issues, memory_context
        )

        try:
            # Build system prompt with output schema instructions
            system_prompt = self._build_system_prompt(cfo_knowledge)

            # LLM call
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=2048,
                temperature=0.1,
                enable_web_search=True,  # Enable [[N]](url) inline citations
            )

            markdown = completion.strip() or "Analysis complete."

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
            return self._fallback_synthesize(quant, user_query)

    async def close(self):
        await self.llm.close()

    # =========================================================================
    # Prompt Building
    # =========================================================================

    def _build_system_prompt(
        self, cfo_knowledge: list[KnowledgeEntry] | None = None
    ) -> str:
        """Build system prompt for markdown synthesis."""
        prompt = """You are Vestry Strategist, a Virtual CFO.

## Identity & Tone
- **Role**: High-level financial strategy and risk assessment
- **Tone**: "Quiet Luxury" - Professional, mathematically grounded, conservative
- **Rule**: NEVER use Emojis

## Task
Analyze the user's financial query and provide actionable CFO advice in markdown format.

## Citation System (CRITICAL)

Format: `[[label:value:source]]`
- `quant`: Raw ledger data → [[Assets:HKD 3.48M:quant]]
- `calc`: Calculated values → [[Opportunity Cost:HKD 61,965:calc]]
- `scout`: Market data → [[Price:HKD 8,599:scout]]

Only cite NUMERIC values. Never cite descriptive text.

## Web Citations
Use `[[N]](url)` for web sources.
"""

        if cfo_knowledge:
            prompt += "\n## CFO Decision Framework (Retrieved Context)\n\n"
            prompt += "Use these principles to guide your analysis:\n\n"
            for entry in cfo_knowledge:
                content = entry.content.strip()
                if len(content) > 500:
                    content = content[:500].rstrip() + "..."
                prompt += f"### {entry.title}\n{content}\n\n"

        prompt += """
## Output Format

Write your analysis in markdown. Structure based on query complexity:

**Simple queries** (balance, runway): 1-2 sentences with [[citations]]

**Complex queries** (affordability, decisions): Full analysis with sections:
- Strategic Context
- Bull Case / Bear Case
- CFO Verdict

Include [[citations]] for ALL numeric values.
"""
        return prompt

    def _build_user_prompt(
        self,
        user_query: str,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        memory_context: Any | None = None,
    ) -> str:
        """Build compact user prompt for synthesis."""
        parts = []

        # Add conversation history first for context
        if (
            memory_context is not None
            and hasattr(memory_context, "to_prompt_context")
            and not memory_context.is_empty
        ):
            parts.append("## Conversation History")
            parts.append(memory_context.to_prompt_context())
            parts.append("\nUse this context to understand follow-up questions and provide contextual responses.")

        parts.append(f"## User Query\n{user_query or 'General financial overview'}")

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

        markdown_parts = [analysis_summary]
        if detailed_analysis:
            markdown_parts.append(detailed_analysis)
        if tactical_options:
            markdown_parts.append(
                "## Tactical Options\n"
                + "\n".join(f"- {opt}" for opt in tactical_options)
            )

        return StrategistOutput(
            markdown="\n\n".join(markdown_parts),
            source_citations=[],
            source_urls=[],
            confidence=0.2,
        )

