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

    # 1. Quant Context (Hard Data)
    if "simulation" in quant:
        sim = quant["simulation"]
        metrics = quant.get("metrics", {})
        prompt_parts.append("--- Financial Simulation Results ---")
        prompt_parts.append(
            f"Current Liquid Assets: {sim.get('liquid_assets_pre', 0):,.2f} HKD"
        )
        prompt_parts.append(
            f"Post-Expense Liquid Assets: {sim.get('liquid_assets_post', 0):,.2f} HKD"
        )
        prompt_parts.append(f"Current Runway: {sim.get('runway_pre_months', 0)} months")
        prompt_parts.append(
            f"Post-Expense Runway: {sim.get('runway_post_months', 0)} months"
        )
        prompt_parts.append(
            f"Monthly Burn Rate: {metrics.get('avg_monthly_expense', 0):,.2f} HKD"
        )
        prompt_parts.append(f"Simulation Status: {sim.get('status', 'Unknown')}\n")
    elif "metrics" in quant:
        m = quant["metrics"]
        prompt_parts.append("--- Financial Health Check ---")
        
        # Net Worth / Liquid Assets (from QuantMetrics.net_worth)
        net_worth = m.get("net_worth", {})
        total_assets = net_worth.get("total_assets", 0)
        if total_assets > 0:
            prompt_parts.append(f"Total Liquid Assets: {total_assets:,.2f} HKD")
        
        # Runway
        survival_runway = m.get("survival_runway", {})
        runway_months = survival_runway.get("months", 0)
        runway_status = survival_runway.get("status", "Unknown")
        prompt_parts.append(f"Runway: {runway_months} months ({runway_status})")
        
        # Burn Rate
        burn_rate = m.get("burn_rate", {})
        burn_mean = burn_rate.get("mean", 0)
        prompt_parts.append(f"Monthly Burn Rate: {burn_mean:,.2f} HKD\n")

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
