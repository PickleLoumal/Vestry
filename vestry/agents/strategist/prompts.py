"""
agents/strategist/prompts.py
Strategist Prompt Construction Logic.

Note: System prompts are now managed via PromptAssembler.
This module only contains the user prompt builder.

Fallbacks are centralized in: vestry/infrastructure/clients/prompt_fallbacks.py
"""

from __future__ import annotations


def build_synthesis_prompt(
    query: str, scout: dict, quant: dict, issues: list[str]
) -> str:
    """Build the User Prompt for advice synthesis"""

    prompt_parts = [f"User Query: {query}\n"]

    # Detect currency from quant data or use default
    base_currency = "HKD"
    if "simulation" in quant:
        sim = quant["simulation"]
        base_currency = sim.get("expense_currency", "HKD")
    elif "metrics" in quant:
        metrics = quant.get("metrics", {})
        net_worth = metrics.get("net_worth", {})
        if isinstance(net_worth, dict):
            base_currency = net_worth.get("base_currency", "HKD")

    # 1. Quant Context (Hard Data)
    if "simulation" in quant:
        sim = quant["simulation"]
        metrics = quant.get("metrics", {})
        prompt_parts.append("--- Financial Simulation Results ---")
        prompt_parts.append(
            f"Current Liquid Assets: {sim.get('liquid_assets_pre', 0):,.2f} {base_currency}"
        )
        prompt_parts.append(
            f"Post-Expense Liquid Assets: {sim.get('liquid_assets_post', 0):,.2f} {base_currency}"
        )
        prompt_parts.append(f"Current Runway: {sim.get('runway_pre_months', 0)} months")
        prompt_parts.append(
            f"Post-Expense Runway: {sim.get('runway_post_months', 0)} months"
        )
        prompt_parts.append(
            f"Monthly Burn Rate: {metrics.get('avg_monthly_expense', 0):,.2f} {base_currency}"
        )
        prompt_parts.append(f"Simulation Status: {sim.get('status', 'Unknown')}\n")
    elif "metrics" in quant:
        m = quant["metrics"]
        prompt_parts.append("--- Financial Health Check ---")
        
        # Net Worth / Liquid Assets (from QuantMetrics.net_worth)
        net_worth = m.get("net_worth", {})
        total_assets = net_worth.get("total_assets", 0)
        total_liabilities = net_worth.get("total_liabilities", 0)
        net_worth_value = net_worth.get("net_worth", 0)
        
        # Update base_currency from net_worth if available
        if isinstance(net_worth, dict):
            base_currency = net_worth.get("base_currency", base_currency)
        
        if total_assets > 0:
            prompt_parts.append(f"Total Assets: {total_assets:,.2f} {base_currency}")
        if total_liabilities > 0:
            prompt_parts.append(f"Total Liabilities: {total_liabilities:,.2f} {base_currency}")
        prompt_parts.append(f"Net Worth: {net_worth_value:,.2f} {base_currency}")
        
        # Financial Structure Analysis (Dynamic profile detection)
        financial_structure = net_worth.get("financial_structure")
        if financial_structure and isinstance(financial_structure, dict):
            prompt_parts.append("\n--- Financial Structure Analysis ---")
            operational_nw = financial_structure.get("operational_net_worth", 0)
            liquidity_months = financial_structure.get("liquidity_coverage_months", 0)
            debt_quality = financial_structure.get("debt_quality_score", 0)
            mortgage_debt = financial_structure.get("mortgage_debt", 0)
            other_debt = financial_structure.get("other_debt", 0)
            liquid_assets = financial_structure.get("liquid_assets", 0)
            tags = financial_structure.get("diagnosis_tags", [])
            
            prompt_parts.append(f"Operational Net Worth (excl. mortgage): {operational_nw:,.2f} {base_currency}")
            prompt_parts.append(f"Liquidity Coverage: {liquidity_months:.1f} months")
            prompt_parts.append(f"Debt Quality Score: {debt_quality:.1f}/100")
            prompt_parts.append(f"Mortgage Debt: {mortgage_debt:,.2f} {base_currency}")
            prompt_parts.append(f"Other Debt (credit cards, loans): {other_debt:,.2f} {base_currency}")
            prompt_parts.append(f"Liquid Assets: {liquid_assets:,.2f} {base_currency}")
            
            if tags:
                prompt_parts.append(f"Profile Tags: {', '.join(tags)}")
                
            # Dynamic financial profile context
            fin_profile = financial_structure.get("financial_profile")
            if fin_profile and isinstance(fin_profile, dict):
                profile_type = fin_profile.get("profile_type", "balanced_financials")
                confidence = fin_profile.get("confidence", 0)
                opt_focus = fin_profile.get("optimization_focus", [])
                
                prompt_parts.append(f"\n📊 FINANCIAL PROFILE: {profile_type} (confidence: {confidence:.0%})")
                if opt_focus:
                    prompt_parts.append(f"Optimization Focus: {', '.join(opt_focus)}")
                
                # Add contextual rules based on actual indicators
                if net_worth_value < 0 and operational_nw > 0:
                    prompt_parts.append("\n⚠️ INTERPRETATION NOTE:")
                    prompt_parts.append("Net worth is negative but operational capital is positive.")
                    prompt_parts.append("This is typically due to mortgage leverage, NOT poor financial health.")
                    prompt_parts.append(f"Focus on operational net worth ({operational_nw:,.0f} {base_currency}) as the relevant metric.")
        
        # Runway
        survival_runway = m.get("survival_runway", {})
        runway_months = survival_runway.get("months", 0)
        runway_status = survival_runway.get("status", "Unknown")
        prompt_parts.append(f"\nRunway: {runway_months} months ({runway_status})")
        
        # Burn Rate
        burn_rate = m.get("burn_rate", {})
        burn_mean = burn_rate.get("mean", 0)
        prompt_parts.append(f"Monthly Burn Rate: {burn_mean:,.2f} {base_currency}\n")

        # Historical Drawdown Analysis (New professional engine integration)
        if drawdown := m.get("historical_drawdown"):
            if isinstance(drawdown, dict):
                scenario = drawdown.get("scenario_id", "crisis")
                loss_pct = drawdown.get("peak_to_trough_loss_pct", 0) * 100
                loss_amt = drawdown.get("peak_to_trough_loss_amount", 0)
                evap_amt = drawdown.get("liquidity_evaporated_amount", 0)
                
                prompt_parts.append("--- 📉 Historical Crisis Simulation ---")
                prompt_parts.append(f"Scenario: {scenario}")
                prompt_parts.append(f"Estimated Portfolio Loss: {loss_pct:.1f}% ({loss_amt:,.2f} {base_currency})")
                prompt_parts.append(f"Liquidity Impact: {evap_amt:,.2f} {base_currency} evaporated in worst month")
                prompt_parts.append(f"Recovery Estimate: {drawdown.get('months_to_recover', 'Unknown')} months\n")

    # 2. Scout Context (Market Intelligence)
    prompt_parts.append("--- Market Intelligence (Scout) ---")
    prompt_parts.append(f"Summary: {scout.get('summary', 'No summary')}")

    if scout.get("market_data"):
        prompt_parts.append("Real-time Market Data:")
        for t, d in scout["market_data"].items():
            prompt_parts.append(f"- {t}: {d.get('price')} {d.get('currency')}")

    if scout.get("signals"):
        prompt_parts.append("Signals:")
        for s in scout["signals"]:
            prompt_parts.append(f"- [{s.get('type', 'info')}] {s.get('description')}")

    # 3. Data Integrity (Trust Layer)
    if issues:
        prompt_parts.append("\n--- Data Integrity Issues (WARNING) ---")
        for i in issues:
            prompt_parts.append(f"- {i}")

    # 4. Instructions
    prompt_parts.append("\n--- Analysis Instructions ---")
    prompt_parts.append(
        "1. Assess Financial Impact: If spending reduces Runway by > 10%, warn severely. If trivial (<1% impact), approve quickly."
    )
    prompt_parts.append(
        "2. RELEVANCE CHECK: Only suggest FX actions if the user's query OR the market data explicitly relates to foreign spending (e.g. Travel, Imports). If buying a local asset (e.g. Car in HK), IGNORE FX rates unless they impact the asset price."
    )
    prompt_parts.append(
        "3. Provide 3 distinct tactical options. Options must be mutually exclusive and logically sound."
    )
    prompt_parts.append("4. Determine the final verdict (Safe/Caution/High Risk).")
    prompt_parts.append(
        "5. 'recommendation' field must be a short, punchy, one-sentence executive summary."
    )

    # Inject JSON Schema Hint (Compatible with models.py)
    prompt_parts.append("\nRespond in JSON format matching this schema:")
    prompt_parts.append("""
{
  "status": "ok"|"warning"|"critical",
  "advice": "Detailed analysis body...",
  "assessment": {
      "cash_flow_status": "SAFE"|"MANAGEABLE"|"STRAINED",
      "runway_status": "HEALTHY"|"ADEQUATE"|"TIGHT"|"CRITICAL",
      "recommendation": "One-sentence executive summary verdict."
  },
  "tactical_options": ["Option 1", "Option 2", "Option 3"]
}
""")

    return "\n".join(prompt_parts)
