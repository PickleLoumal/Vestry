"""
Data Formatters for Strategist User Prompt.

Transforms raw Quant/Scout data into structured prompt sections.
Keeps agent.py clean by extracting data formatting logic.
"""

from __future__ import annotations

from typing import Any


def format_quant_data(quant: dict[str, Any], base_currency: str = "HKD") -> tuple[str, str]:
    """
    Format Quant data into a prompt section.
    
    Args:
        quant: Raw quant data dict
        base_currency: Currency code for formatting
        
    Returns:
        Tuple of (formatted_section, detected_currency)
    """
    if not quant:
        return (
            "## Financial Data\n"
            "**NO QUANT DATA AVAILABLE.** "
            "No financial tools were executed for this query. "
            "Do NOT fabricate any user financial metrics. "
            "If the analysis requires financial data (runway, liquid assets, "
            "opportunity cost), state that this data is unavailable."
        ), base_currency
    
    parts: list[str] = []
    metrics = quant.get("metrics", {})
    meta = quant.get("meta", {})
    query_type = meta.get("query_type", "")
    
    # Detect currency from data
    if nw := metrics.get("net_worth"):
        if isinstance(nw, dict):
            base_currency = nw.get("base_currency", base_currency)
    elif sim := quant.get("simulation"):
        base_currency = sim.get("expense_currency", base_currency)
    
    # Route by query type
    if query_type == "expense_breakdown":
        parts.append(_format_expense_breakdown(meta, metrics, base_currency))
    elif query_type == "income_breakdown":
        parts.append(_format_income_breakdown(meta, metrics, base_currency))
    elif query_type == "balance":
        parts.append(_format_balance(metrics, base_currency))
    elif query_type == "cashflow":
        parts.append(_format_cashflow(meta, metrics, base_currency))
    elif "simulation" in quant:
        parts.append(_format_simulation(quant, base_currency))
    else:
        parts.append(_format_general_metrics(metrics, base_currency))
    
    return "\n".join(filter(None, parts)), base_currency


def format_scout_data(scout: dict[str, Any]) -> str:
    """
    Format Scout data into a prompt section.
    
    Args:
        scout: Raw scout data dict
        
    Returns:
        Formatted Market Intelligence section
    """
    if not scout:
        return ""
    
    parts: list[str] = []
    
    if summary := scout.get("summary"):
        parts.append(f"Summary: {summary[:3000]}")
    
    if signals := scout.get("signals"):
        if isinstance(signals, list) and signals:
            parts.append("Key Insights:")
            for sig in signals[:5]:
                if isinstance(sig, dict):
                    parts.append(f"- {sig.get('headline', sig.get('text', str(sig)[:100]))}")
                elif isinstance(sig, str):
                    parts.append(f"- {sig[:100]}")
    
    # FX Rates (injected from market_fx_rates tool)
    if fx_data := scout.get("fx_rates"):
        if isinstance(fx_data, dict):
            rates = fx_data.get("rates", fx_data)
            base = fx_data.get("base_currency", fx_data.get("base", ""))
            if rates and isinstance(rates, dict):
                parts.append(f"\n### Real-Time Exchange Rates (base: {base})")
                for pair, rate in sorted(rates.items()):
                    if isinstance(rate, (int, float)):
                        # Cross-pair keys: "USD_HKD" → "USD/HKD"
                        display_pair = pair.replace("_", "/") if "_" in pair else f"{base}/{pair}"
                        parts.append(f"- {display_pair}: {rate:.4f}")

    if source_urls := scout.get("source_urls"):
        if isinstance(source_urls, list) and source_urls:
            parts.append("\n### Available Sources")
            for i, url in enumerate(source_urls[:10], 1):
                domain = url.split("/")[2] if "://" in url else url[:50]
                parts.append(f"[{i}] {domain}: {url}")
    
    if parts:
        return "## Market Intelligence\n" + "\n".join(parts)
    return ""


def format_memory_context(memory_context: Any) -> str:
    """
    Format conversation history into a prompt section.
    
    Args:
        memory_context: MemoryContext object with conversation history
        
    Returns:
        Formatted Conversation History section
    """
    if (
        memory_context is not None
        and hasattr(memory_context, "to_prompt_context")
        and not memory_context.is_empty
    ):
        return (
            "## Conversation History\n"
            f"{memory_context.to_prompt_context()}\n\n"
            "Use this context to understand follow-up questions."
        )
    return ""


# =============================================================================
# Private Formatters
# =============================================================================


def _format_expense_breakdown(meta: dict, metrics: dict, currency: str) -> str:
    period = meta.get("period", "last_month")
    total = meta.get("total_expense", 0)
    top = metrics.get("top_expenses", [])
    
    lines = [
        "## Expense Data",
        f"**Period: {period}**",
        f"**Total Expense: {currency} {total:,.0f}**",
    ]
    if top:
        lines.append("\n### Top Categories:")
        for name, amount in top[:10]:
            lines.append(f"- {name}: {amount}")
    return "\n".join(lines)


def _format_income_breakdown(meta: dict, metrics: dict, currency: str) -> str:
    period = meta.get("period", "last_month")
    total = meta.get("total_income", 0)
    sources = metrics.get("income_summary", [])
    
    lines = [
        "## Income Data",
        f"**Period: {period}**",
        f"**Total Income: {currency} {total:,.0f}**",
    ]
    if sources:
        lines.append("\n### Income Sources:")
        for name, amount in sources[:10]:
            lines.append(f"- {name}: {amount}")
    return "\n".join(lines)


def _format_balance(metrics: dict, currency: str) -> str:
    nw = metrics.get("net_worth", {})
    if not isinstance(nw, dict):
        return ""
    
    lines = [
        "## Balance Summary",
        f"- Net Worth: {currency} {nw.get('net_worth', 0):,.0f}",
        f"- Total Assets: {currency} {nw.get('total_assets', 0):,.0f}",
        f"- Total Liabilities: {currency} {nw.get('total_liabilities', 0):,.0f}",
    ]
    if fs := nw.get("financial_structure"):
        lines.append(f"- Liquid Assets: {currency} {fs.get('liquid_assets', 0):,.0f}")
    return "\n".join(lines)


def _format_cashflow(meta: dict, metrics: dict, currency: str) -> str:
    months = meta.get("months", 6)
    cash_flow = metrics.get("cash_flow", [])
    
    if not cash_flow:
        return f"## Cash Flow Data (Last {months} months)\nNo data available."
    
    total_income = sum(cf.get("income", 0) if isinstance(cf, dict) else cf.income for cf in cash_flow)
    total_expense = sum(cf.get("expense", 0) if isinstance(cf, dict) else cf.expense for cf in cash_flow)
    total_net = sum(cf.get("net", 0) if isinstance(cf, dict) else cf.net for cf in cash_flow)
    
    lines = [
        f"## Cash Flow Data (Last {months} months)",
        f"- Total Income: {currency} {total_income:,.0f}",
        f"- Total Expense: {currency} {total_expense:,.0f}",
        f"- Net Flow: {currency} {total_net:,.0f}",
    ]
    if total_net < 0:
        avg_burn = abs(total_net / len(cash_flow))
        lines.append(f"- Avg Monthly Burn: {currency} {avg_burn:,.0f}")
    return "\n".join(lines)


def _format_simulation(quant: dict, currency: str) -> str:
    sim = quant.get("simulation", {})
    
    lines = [
        "## Financial Simulation Results",
        f"**VERDICT: {sim.get('status', 'Unknown')}**",
        f"- Current Assets: {currency} {sim.get('liquid_assets_pre', 0):,.0f}",
        f"- Post-Expense Assets: {currency} {sim.get('liquid_assets_post', 0):,.0f}",
        f"- Current Runway: {sim.get('runway_pre_months', 0):.1f} months",
        f"- Post-Expense Runway: {sim.get('runway_post_months', 0):.1f} months",
    ]
    if expense := sim.get("expense_buffered_hkd"):
        lines.append(f"- Expense Amount: {currency} {expense:,.0f}")
    
    # Risk Assessment
    if risk := quant.get("risk_assessment"):
        if isinstance(risk, dict):
            lines.extend([
                "\n### Risk Assessment (Quant Engine)",
                f"**RECOMMENDATION: {risk.get('recommendation', 'Unknown')}**",
                f"- Concentration Ratio: {risk.get('concentration_ratio', 0)*100:.1f}%",
                f"- Opportunity Cost (10yr): {currency} {risk.get('opportunity_cost_10yr', 0):,.0f}",
                f"- Emergency Fund After: {risk.get('liquidity_coverage_post', 0):.1f} months",
            ])
            if bull := risk.get("bull_factors"):
                if isinstance(bull, list) and bull:
                    lines.append("\n**Bull Case:**")
                    lines.extend(f"- {f}" for f in bull)
            if bear := risk.get("bear_factors"):
                if isinstance(bear, list) and bear:
                    lines.append("\n**Bear Case:**")
                    lines.extend(f"- {f}" for f in bear)
    
    return "\n".join(lines)


def _format_general_metrics(metrics: dict, currency: str) -> str:
    if not metrics:
        return ""
    
    lines = ["## Financial Data"]
    
    if nw := metrics.get("net_worth"):
        if isinstance(nw, dict):
            lines.extend([
                f"- Net Worth: {currency} {nw.get('net_worth', 0):,.0f}",
                f"- Total Assets: {currency} {nw.get('total_assets', 0):,.0f}",
                f"- Total Liabilities: {currency} {nw.get('total_liabilities', 0):,.0f}",
            ])
            if fs := nw.get("financial_structure"):
                if isinstance(fs, dict):
                    # Debt quality is 0-1 scale, convert to percentage
                    debt_score = fs.get('debt_quality_score', 0)
                    debt_display = f"{debt_score * 100:.0f}/100" if debt_score <= 1 else f"{debt_score:.0f}/100"
                    lines.extend([
                        "\n### Financial Structure",
                        f"- Operational Net Worth: {currency} {fs.get('operational_net_worth', 0):,.0f}",
                        f"- Liquidity Coverage: {fs.get('liquidity_coverage_months', 0):.1f} months",
                        f"- Debt Quality Score: {debt_display}",
                    ])
    
    if runway := metrics.get("survival_runway"):
        if isinstance(runway, dict):
            runway_months = runway.get('months', 0)
            # Format with 1 decimal place for readability
            lines.append(f"- Runway: {runway_months:.1f} months ({runway.get('status', 'N/A')})")
    
    if burn := metrics.get("burn_rate"):
        if isinstance(burn, dict):
            lines.append(f"- Monthly Burn: {currency} {burn.get('mean', 0):,.0f}")
    
    return "\n".join(lines) if len(lines) > 1 else ""
