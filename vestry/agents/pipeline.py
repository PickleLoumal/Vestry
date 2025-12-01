"""
End-to-end Phase 3 pipeline: Scout -> Quant -> Guardian -> Strategist.
"""
from __future__ import annotations

from typing import Any, Dict

from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant import QuantAgent
from vestry.agents.scout import ScoutAgent
from vestry.agents.strategist import StrategistAgent


def run_pipeline(portfolio: list[str] | None = None) -> Dict[str, Any]:
    scout_agent = ScoutAgent()
    quant_agent = QuantAgent()
    guardian_agent = GuardianAgent()
    strategist_agent = StrategistAgent()

    scout_payload = scout_agent.gather(portfolio=portfolio)
    quant_report = quant_agent.perform_deep_scan()
    expense_rows = quant_report["metrics"]["top_expenses"]
    issues = guardian_agent.verify_expense_summary(expense_rows)
    quant_report = guardian_agent.guard(quant_report)

    return strategist_agent.synthesize(scout=scout_payload, quant=quant_report, issues=issues + quant_report.get("issues", []))
