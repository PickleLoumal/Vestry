"""
StrategistAgent: aggregates outputs from Scout, Guardian, Quant into a user-facing recommendation stub.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from vestry.agents.scout.llm import AsyncLLMClient


class StrategistAgent:
    def __init__(self):
        self.llm = AsyncLLMClient()

    async def synthesize(
        self, 
        scout: Dict[str, Any], 
        quant: Dict[str, Any], 
        issues: List[str], 
        user_query: str = ""
    ) -> Dict[str, Any]:
        """
        Return a synthesized recommendation payload using LLM for deep reasoning.
        """
        # 1. Fast path if LLM not enabled or simple check needed
        if not self.llm.enabled:
            return self._fallback_synthesize(scout, quant, issues)

        # 2. Build Context for LLM
        system_prompt = (
            "You are Vestry Strategist, a high-level financial advisor for a HNW individual. "
            "Your goal is to synthesize Market Intelligence (Scout) and Financial Hard Data (Quant) "
            "to provide a professional, actionable, and numerically grounded recommendation. "
            "Output must be valid JSON strictly following the schema."
        )

        user_prompt = self._build_prompt(user_query, scout, quant, issues)

        # 3. LLM Inference
        try:
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                max_tokens=1024,
                temperature=0.2,
                json_mode=True
            )
            data = self._parse_json_block(completion)
            
            # 4. Merge LLM output with raw data structure
            return {
                "status": data.get("status", "ok"),
                "advice": data.get("recommendation", "Review your financials."),
                "assessment": {
                    "cash_flow_status": data.get("cash_flow_status", "UNKNOWN"),
                    "runway_status": data.get("runway_status", "UNKNOWN"),
                    "recommendation": data.get("recommendation", "No recommendation generated.")
                },
                "tactical_options": data.get("tactical_options", []),
                "scout": scout,
                "quant": quant,
                "issues": issues,
            }

        except Exception as e:
            print(f"[Strategist] Synthesis Error: {e}")
            return self._fallback_synthesize(scout, quant, issues)
    
    async def close(self):
        await self.llm.close()

    def _fallback_synthesize(self, scout, quant, issues) -> Dict[str, Any]:
        """Original deterministic logic as fallback."""
        if "simulation" in quant:
            sim = quant["simulation"]
            sim_status = sim.get("status", "Unknown")
            runway_post = sim.get("runway_post_months", 0.0)
            
            if sim_status == "Safe":
                status = "ok"
                advice = f"✅ Green Light: Simulated expense is safe. Post-trip runway remains healthy at {runway_post:.1f} months."
            elif sim_status == "Warning":
                status = "warning" 
                advice = f"⚠️ Caution: This expense tightens your runway to {runway_post:.1f} months. Consider reducing costs."
            else:
                status = "critical"
                advice = f"🔴 High Risk: This expense drops runway to {runway_post:.1f} months ({sim_status}). Recommended to postpone."

            if issues:
                advice += " (Note: Data quality issues detected, verify balances)."
            
            return {
                "status": status,
                "advice": advice,
                "assessment": {
                    "cash_flow_status": "SAFE" if sim_status == "Safe" else "STRAINED",
                    "runway_status": "HEALTHY" if sim_status == "Safe" else "CRITICAL",
                    "recommendation": advice
                },
                "tactical_options": ["Review expense necessity", "Check alternative funding sources"],
                "scout": scout,
                "quant": quant,
                "issues": issues,
            }
        else:
            status = "ok" if not issues else "needs_review"
            advice = "Overall spending is within range; monitor discretionary items." if not issues else "Resolve issues before acting."
            return {
                "status": status,
                "advice": advice,
                "scout": scout,
                "quant": quant,
                "issues": issues,
            }

    def _build_prompt(self, query: str, scout: Dict, quant: Dict, issues: List[str]) -> str:
        prompt = f"User Query: {query}\n\n"
        
        # Add Quant Context
        if "simulation" in quant:
            sim = quant["simulation"]
            metrics = quant.get("metrics", {})
            prompt += "--- Financial Simulation Results ---\n"
            prompt += f"Current Liquid Assets: {sim.get('liquid_assets_pre', 0):,.2f} HKD\n"
            prompt += f"Post-Expense Liquid Assets: {sim.get('liquid_assets_post', 0):,.2f} HKD\n"
            prompt += f"Current Runway: {sim.get('runway_pre_months', 0):.1f} months\n"
            prompt += f"Post-Expense Runway: {sim.get('runway_post_months', 0):.1f} months\n"
            prompt += f"Monthly Burn Rate: {metrics.get('avg_monthly_expense', 0):,.2f} HKD\n"
            prompt += f"Simulation Status: {sim.get('status', 'Unknown')}\n"
        elif "metrics" in quant:
            m = quant["metrics"]
            prompt += "--- Financial Health Check ---\n"
            prompt += f"Runway: {m.get('survival_runway', {}).get('months', 0)} months\n"
            prompt += f"Burn Rate: {m.get('burn_rate', {}).get('mean', 0)}\n"

        # Add Scout Context
        prompt += "\n--- Market Intelligence (Scout) ---\n"
        prompt += f"Summary: {scout.get('summary', 'No summary')}\n"
        if scout.get("market_data"):
            prompt += "Real-time Market Data:\n"
            for t, d in scout["market_data"].items():
                prompt += f"- {t}: {d.get('price')} {d.get('currency')}\n"

        if scout.get("signals"):
            prompt += "Signals:\n"
            for s in scout["signals"]:
                 prompt += f"- [{s.get('type', 'info')}] {s.get('description')}\n"
        
        if issues:
            prompt += "\n--- Data Integrity Issues ---\n"
            for i in issues:
                prompt += f"- {i}\n"

        prompt += "\n--- Task ---\n"
        prompt += (
            "Analyze the financial impact of the user's request combined with market intelligence. "
            "You are a cynical, ultra-rational financial strategist. Do not be polite. Be precise.\n"
            "1. If the user is spending significantly, check if the Runway impact is > 10%. If so, warn them severely.\n"
            "2. Look at the FX rates in Market Data. If JPY is cheap (<0.055 HKD), explicitly suggest pre-booking.\n"
            "3. Provide 3 distinct tactical options that are SPECIFIC to the numbers provided (e.g. 'Swap 20k HKD to JPY at 0.051').\n"
            "4. Determine the final verdict (Safe/Caution/High Risk).\n"
            "Respond in JSON format:\n"
            "{\n"
            '  "status": "ok"|"warning"|"critical",\n'
            '  "cash_flow_status": "SAFE"|"MANAGEABLE"|"STRAINED",\n'
            '  "runway_status": "HEALTHY"|"ADEQUATE"|"TIGHT"|"CRITICAL",\n'
            '  "recommendation": "One sentence executive summary verdict.",\n'
            '  "tactical_options": ["Option 1", "Option 2", "Option 3"]\n'
            "}"
        )
        
        return prompt

    def _parse_json_block(self, text: str) -> Dict[str, Any]:
        try:
            return json.loads(text)
        except:
            match = re.search(r"\{.*\}", text, flags=re.S)
            if match:
                return json.loads(match.group(0))
            return {}

