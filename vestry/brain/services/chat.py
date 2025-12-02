from typing import Dict, Any, List
from vestry.agents.scout.agent import ScoutAgent
from vestry.agents.scout.models import ScoutTask
from vestry.agents.quant.agent import QuantAgent
from vestry.agents.strategist import StrategistAgent

async def analyze_spending_scenario_service(
    scenario_query: str,
    proposed_expense: float,
    expense_currency: str = "HKD",
    portfolio_context: List[str] = None
) -> Dict[str, Any]:
    """
    Service function for analyzing spending scenarios.
    Identical logic to scout_quant.py but designed for API usage.
    """
    scout = ScoutAgent()
    quant = QuantAgent()
    strategist = StrategistAgent()
    
    try:
        # Phase 1: Scout
        scout_task = ScoutTask(
            query=scenario_query,
            context=[
                f"proposed_expense:{expense_currency}{proposed_expense}",
                "destination:Tokyo,Japan",
                "timeframe:next_month"
            ],
            depth="deep"
        )
        
        scout_intel = await scout.gather(
            task=scout_task,
            portfolio=portfolio_context or ["HKD", "JPY", "USD"]
        )
        
        # Extract FX
        jpy_rate = None
        for ticker, data in scout_intel.market_data.items():
            if "JPY" in ticker.upper():
                jpy_rate = data.price
                break
        
        # ... (Scout logic remains same) ...
        
        # Phase 2: Quant (New Logic)
        # FX Conversion for Simulator
        fx_rate_for_sim = 1.0
        if expense_currency == "JPY" and jpy_rate:
             # jpy_rate is USD/JPY (e.g. 156)
             # HKD is ~7.8 USD
             # 1 JPY = (1/156) USD * 7.8 HKD/USD = 7.8/156 HKD
             fx_rate_for_sim = 7.8 / jpy_rate
        elif expense_currency == "USD":
             fx_rate_for_sim = 7.8

        quant_result = quant.simulate_spending_plan(
            expense_amount=proposed_expense,
            expense_currency=expense_currency,
            fx_rate=fx_rate_for_sim,
            safety_margin_pct=0.05 # 5% buffer
        )
        
        sim = quant_result["simulation"]
        metrics = quant_result["metrics"]
        
        # Phase 3: Strategist (LLM Synthesis)
        strat_report = await strategist.synthesize(
            scout=scout_intel.model_dump(),
            quant=quant_result,
            issues=[],
            user_query=scenario_query
        )

        # Map to API response structure
        return {
            "query": scenario_query,
            "proposed_expense": {
                "amount": proposed_expense,
                "currency": expense_currency,
                "hkd_equivalent": sim["expense_base_hkd"]
            },
            "current_position": {
                "liquid_assets": sim["liquid_assets_pre"],
                "avg_monthly_income": metrics["avg_monthly_income"],
                "avg_monthly_expense": metrics["avg_monthly_expense"],
                "avg_net_flow": metrics["avg_monthly_net_flow"],
                "current_runway_months": sim["runway_pre_months"]
            },
            "post_trip_projection": {
                "simulated_expense": metrics["avg_monthly_expense"] + sim["expense_buffered_hkd"], # One-off impact visualized
                "simulated_net_flow": metrics["avg_monthly_net_flow"] - sim["expense_buffered_hkd"],
                "new_runway_months": sim["runway_post_months"],
                "cash_after_trip": sim["liquid_assets_post"]
            },
            "assessment": strat_report["assessment"],
            "tactical_options": strat_report["tactical_options"],
            "scout_intel": {
                "summary": scout_intel.summary,
                "signals": [s.model_dump() for s in scout_intel.signals],
                "market_data": {k: v.model_dump() for k, v in scout_intel.market_data.items()}
            }
        }

    finally:
        await scout.close()
        await strategist.close()

