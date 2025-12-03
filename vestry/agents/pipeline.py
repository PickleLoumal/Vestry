"""
End-to-end Phase 3 pipeline: Scout -> Quant -> Guardian -> Strategist.
Updated to support Async Scout.
"""
from __future__ import annotations

from typing import Any, Dict

from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant import QuantAgent
from vestry.agents.scout import ScoutAgent, ScoutTask
from vestry.agents.strategist import StrategistAgent


async def run_pipeline(portfolio: list[str] | None = None, query: str = "Portfolio and macro watch") -> Dict[str, Any]:
    scout_agent = ScoutAgent()
    quant_agent = QuantAgent()
    guardian_agent = GuardianAgent()
    strategist_agent = StrategistAgent()

    try:
        # 1. Scout (Async)
        scout_task = ScoutTask(
            query=query,
            context=[f"ticker:{ticker}" for ticker in (portfolio or [])],
            depth="shallow",
        )
        # Await the async gather
        scout_payload_obj = await scout_agent.gather(task=scout_task, portfolio=portfolio)
        # Convert model to dict for compatibility with other agents if needed
        scout_payload = scout_payload_obj.model_dump()

        # 2. Quant (Async) - Dynamic Dispatch based on Intent
        intent = scout_payload_obj.intent
        
        if intent.intent_type == "simulation" and intent.simulation_params:
            # Extract parameters
            amount = intent.simulation_params.get("amount", 0.0)
            currency = intent.simulation_params.get("currency", "HKD")
            
            # Attempt to find relevant FX rate from Scout findings
            # e.g. if currency is JPY, look for JPY in market data
            fx_rate = 1.0
            if currency != "HKD":
                # Naive search for now: look for exact currency match in market data keys
                # Real logic should use a more robust FX lookup
                for ticker, data in scout_payload_obj.market_data.items():
                    if currency in ticker:
                        # Assuming ticker is like USDJPY=X, and price is ~150
                        # Need to convert to HKD. 
                        # This logic mirrors scout_quant.py but is simplified for pipeline demo
                        # If JPY rate found (e.g. 155), and we want HKD eq.
                        # 1 JPY = (1/155) USD * 7.8 HKD = 0.05 HKD
                        pass 
                
                # Fallback for demo: use standard approximate rates if not found
                if currency == "USD":
                    fx_rate = 7.8
                elif currency == "JPY":
                    fx_rate = 0.05 # Approx 1 HKD = 20 JPY
            
            quant_report = await quant_agent.simulate_spending_plan(
                expense_amount=amount,
                expense_currency=currency,
                fx_rate=fx_rate
            )
        else:
            # Default to deep scan
            quant_report = await quant_agent.perform_deep_scan()
        
        # 3. Guardian (Sync)
        # Guardian needs to handle different report structures
        if "metrics" in quant_report and "top_expenses" in quant_report["metrics"]:
            expense_rows = quant_report["metrics"]["top_expenses"]
            issues = guardian_agent.verify_expense_summary(expense_rows)
        else:
            issues = [] # Skip expense verification for simulation reports for now
            
        quant_report = guardian_agent.guard(quant_report)

        # 4. Strategist (Async LLM)
        return await strategist_agent.synthesize(
            scout=scout_payload, 
            quant=quant_report, 
            issues=issues + quant_report.get("issues", []),
            user_query=query
        )
    finally:
        # Ensure resources are cleaned up
        await scout_agent.close()
        await strategist_agent.close()
