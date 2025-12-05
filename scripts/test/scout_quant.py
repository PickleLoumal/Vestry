"""
Vestry Integrated Demo: Scout + Quant Collaboration
Simulates: "If I spend 30k on a Tokyo trip next month, is my cash flow safe?"

This script demonstrates:
1. Scout gathers external intelligence (FX rates, travel costs, market data)
2. Quant analyzes user's actual financial position from Firefly ledger
3. Combined reasoning produces actionable advice
"""

import asyncio
import os
import sys
from typing import Any

from dotenv import load_dotenv

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from vestry.agents.quant.agent import QuantAgent
from vestry.agents.scout.agent import ScoutAgent
from vestry.agents.scout.models import ScoutTask

# Load environment variables
load_dotenv("config/.env.local")


async def analyze_spending_scenario(
    scenario_query: str,
    proposed_expense: float,
    expense_currency: str = "HKD",
    portfolio_context: list[str] = None,
) -> dict[str, Any]:
    """
    Full-stack analysis combining Scout intelligence and Quant financials.

    Args:
        scenario_query: Natural language query for Scout
        proposed_expense: The amount user wants to spend
        expense_currency: Currency of the expense
        portfolio_context: User's currency/asset holdings for FX relevance

    Returns:
        Comprehensive analysis with recommendation
    """
    print("=" * 70)
    print("🏛️  VESTRY FINANCIAL ADVISOR")
    print("=" * 70)
    print(f'\n📝 User Query: "{scenario_query}"')
    print(f"💰 Proposed Expense: {expense_currency} ${proposed_expense:,.0f}")
    print("-" * 70)

    # ========== PHASE 1: SCOUT - External Intelligence ==========
    print("\n🦅 [SCOUT] Gathering external intelligence...")

    scout = ScoutAgent()
    quant = QuantAgent()

    try:
        # Scout Task: Get FX rates and travel cost context
        scout_task = ScoutTask(
            query=scenario_query,
            context=[
                f"proposed_expense:{expense_currency}{proposed_expense}",
                "destination:Tokyo,Japan",
                "timeframe:next_month",
            ],
            depth="deep",
        )

        scout_intel = await scout.gather(
            task=scout_task, portfolio=portfolio_context or ["HKD", "JPY", "USD"]
        )

        print(f"   ✓ Web Search: {len(scout_intel.signals)} signals found")
        print(f"   ✓ Market Data: {len(scout_intel.market_data)} tickers")

        # Extract FX rate if available
        jpy_rate = None
        for ticker, data in scout_intel.market_data.items():
            if "JPY" in ticker.upper():
                jpy_rate = data.price
                print(f"   ✓ JPY Rate: {jpy_rate:.4f}")
                break

        # ========== PHASE 2: QUANT - Internal Ledger Analysis ==========
        print("\n📊 [QUANT] Analyzing your financial position...")

        quant_report = quant.perform_deep_scan()

        # Extract key metrics (all nested under "metrics")
        metrics = quant_report.get("metrics", {})
        runway_data = metrics.get("survival_runway", {})
        net_worth_data = metrics.get("net_worth", {})
        cash_flow_data = metrics.get("cash_flow", [])

        # Calculate average monthly figures
        if cash_flow_data:
            avg_income = sum(cf["income"] for cf in cash_flow_data) / len(
                cash_flow_data
            )
            avg_expense = sum(cf["expense"] for cf in cash_flow_data) / len(
                cash_flow_data
            )
            avg_net_flow = avg_income - avg_expense
        else:
            avg_income = 0
            avg_expense = 0
            avg_net_flow = 0

        current_cash = net_worth_data.get("total_assets", 0) - net_worth_data.get(
            "total_liabilities", 0
        )
        liquid_assets = net_worth_data.get("total_assets", 0)

        print(f"   ✓ Liquid Assets: HKD ${liquid_assets:,.0f}")
        print(f"   ✓ Avg Monthly Income: HKD ${avg_income:,.0f}")
        print(f"   ✓ Avg Monthly Expense: HKD ${avg_expense:,.0f}")
        print(f"   ✓ Avg Net Cash Flow: HKD ${avg_net_flow:,.0f}")
        print(f"   ✓ Current Runway: {runway_data.get('months', 'N/A')} months")

        # ========== PHASE 3: SCENARIO SIMULATION ==========
        print("\n🧮 [SIMULATION] Modeling the impact of your trip...")

        # Convert expense to HKD if needed
        expense_in_hkd = proposed_expense
        if expense_currency == "JPY" and jpy_rate:
            expense_in_hkd = proposed_expense * jpy_rate
        elif expense_currency == "USD":
            expense_in_hkd = proposed_expense * 7.8  # Default USD/HKD

        # Simulate next month with the trip
        simulated_expense = avg_expense + expense_in_hkd
        simulated_net_flow = avg_income - simulated_expense

        # Calculate new runway after the trip
        cash_after_trip = liquid_assets - expense_in_hkd
        if avg_expense > 0:
            new_runway_months = cash_after_trip / avg_expense
        else:
            new_runway_months = float("inf")

        # Determine safety status
        if simulated_net_flow >= 0:
            cash_flow_status = "SAFE"
            cash_flow_emoji = "🟢"
            recommendation = (
                "Your cash flow remains positive. The trip is financially viable."
            )
        elif simulated_net_flow > -avg_income * 0.5:
            cash_flow_status = "MANAGEABLE"
            cash_flow_emoji = "🟡"
            recommendation = (
                "Minor cash flow pressure. Consider pausing one discretionary expense."
            )
        else:
            cash_flow_status = "STRAINED"
            cash_flow_emoji = "🔴"
            recommendation = "Significant cash flow impact. Consider splitting the expense or delaying."

        # Runway assessment
        if new_runway_months >= 12:
            runway_status = "HEALTHY"
        elif new_runway_months >= 6:
            runway_status = "ADEQUATE"
        elif new_runway_months >= 3:
            runway_status = "TIGHT"
        else:
            runway_status = "CRITICAL"

        # ========== PHASE 4: GENERATE REPORT ==========
        print("\n" + "=" * 70)
        print("📋 VESTRY ANALYSIS REPORT")
        print("=" * 70)

        print(f"\n{cash_flow_emoji} Cash Flow Impact: {cash_flow_status}")
        print(f"   • Current Monthly Net: HKD ${avg_net_flow:+,.0f}")
        print(f"   • Post-Trip Monthly Net: HKD ${simulated_net_flow:+,.0f}")
        print(f"   • Delta: HKD ${simulated_net_flow - avg_net_flow:+,.0f}")

        print(f"\n💼 Runway Analysis: {runway_status}")
        print(f"   • Current Runway: {runway_data.get('months', 'N/A')} months")
        print(f"   • Post-Trip Runway: {new_runway_months:.1f} months")

        print("\n🎯 Recommendation:")
        print(f"   {recommendation}")

        # Tactical suggestions
        print("\n📌 Tactical Options:")
        if simulated_net_flow < 0:
            print("   1. Pause IBKR monthly investment (saves ~HKD $20,000)")
            print("   2. Use credit card points for flights (saves ~HKD $8,000)")
            print("   3. Book accommodations in Yen now (JPY is weak)")
        else:
            print("   1. Proceed with trip as planned")
            print("   2. Consider booking in JPY to lock in favorable rates")
            if jpy_rate:
                print(
                    f"   3. Current JPY rate ({jpy_rate:.4f}) is favorable for travel"
                )

        # Scout insights
        if scout_intel.signals:
            print("\n🌐 Market Intelligence (Scout):")
            for i, signal in enumerate(scout_intel.signals[:3], 1):
                icon = (
                    "📈"
                    if signal.type == "opportunity"
                    else "⚠️"
                    if signal.type == "risk"
                    else "ℹ️"
                )
                print(f"   {i}. {icon} {signal.description[:80]}...")

        print("\n" + "=" * 70)

        # Return structured result
        return {
            "query": scenario_query,
            "proposed_expense": {
                "amount": proposed_expense,
                "currency": expense_currency,
                "hkd_equivalent": expense_in_hkd,
            },
            "current_position": {
                "liquid_assets": liquid_assets,
                "avg_monthly_income": avg_income,
                "avg_monthly_expense": avg_expense,
                "avg_net_flow": avg_net_flow,
                "current_runway_months": runway_data.get("months"),
            },
            "post_trip_projection": {
                "simulated_expense": simulated_expense,
                "simulated_net_flow": simulated_net_flow,
                "new_runway_months": new_runway_months,
                "cash_after_trip": cash_after_trip,
            },
            "assessment": {
                "cash_flow_status": cash_flow_status,
                "runway_status": runway_status,
                "recommendation": recommendation,
            },
            "scout_intel": {
                "summary": scout_intel.summary,
                "signals_count": len(scout_intel.signals),
                "market_data": {
                    k: v.model_dump() for k, v in scout_intel.market_data.items()
                },
            },
        }

    finally:
        await scout.close()


async def main():
    """
    Demo: Tokyo Trip Scenario
    """
    print("\n" + "🗾" * 35)
    print("   VESTRY DEMO: Tokyo Trip Financial Analysis")
    print("🗾" * 35 + "\n")

    # The exact scenario from the frontend demo
    result = await analyze_spending_scenario(
        scenario_query="If I spend 30k HKD on a Tokyo trip next month, is my cash flow safe? What's the impact on my runway?",
        proposed_expense=30000,
        expense_currency="HKD",
        portfolio_context=["HKD", "JPY", "USD"],
    )

    # Optional: Save full report to JSON
    # with open("trip_analysis.json", "w") as f:
    #     json.dump(result, f, indent=2, default=str)

    print("\n✅ Analysis Complete.")
    print(f"   Final Verdict: {result['assessment']['cash_flow_status']}")
    print(
        f"   Runway After Trip: {result['post_trip_projection']['new_runway_months']:.1f} months"
    )


if __name__ == "__main__":
    asyncio.run(main())
