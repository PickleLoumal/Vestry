"""
agents/strategist/agent.py
StrategistAgent: CFO Orchestrator.
Aggregates Scout, Guardian, Quant outputs, generates advice via LLM with Pydantic validation.

Architecture (v2.1 - Atomic Prompts):
- Uses PromptAssembler for centralized prompt management
- Supports component composition from shared atoms
- Fallback handling via prompt_fallbacks registry
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from langfuse import observe

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.prompts import PromptAssembler, get_prompt_assembler
from vestry.prompts.strategist import STRATEGIST_CFO

from .models import Assessment, StrategistOutput
from .prompts import build_synthesis_prompt


class StrategistAgent:
    def __init__(self, prompt_assembler: PromptAssembler | None = None):
        self.llm = AsyncLLMClient()
        self.prompts = prompt_assembler or get_prompt_assembler()

    @observe(name="strategist_synthesize")
    async def synthesize(
        self,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
    ) -> dict[str, Any]:
        """
        Generate synthesized advice.
        Returns a dictionary to maintain compatibility with the Pipeline.
        """
        total_start = time.time()
        print("[Strategist] 🧠 synthesize() START")
        print(
            f"[Strategist]   Query: '{user_query[:50]}...'"
            if user_query
            else "[Strategist]   Query: (empty)"
        )
        print(f"[Strategist]   Scout data: {len(scout)} keys")
        print(f"[Strategist]   Quant data: {len(quant)} keys")
        print(f"[Strategist]   Issues: {len(issues)}")

        # 1. Fast Path / Fallback
        if not self.llm.enabled:
            print("[Strategist] ⚡ LLM disabled, using fallback")
            result = self._fallback_synthesize(scout, quant, issues).model_dump()
            print(
                f"[Strategist] ✅ synthesize() COMPLETE (fallback) ({time.time() - total_start:.2f}s)"
            )
            return result

        # 2. Build Prompt
        prompt_start = time.time()
        print("[Strategist]   📝 Building prompt...")
        user_prompt = build_synthesis_prompt(user_query, scout, quant, issues)
        print(
            f"[Strategist]   ✓ Prompt built ({time.time() - prompt_start:.2f}s) - {len(user_prompt)} chars"
        )

        # 3. LLM Inference
        try:
            llm_start = time.time()
            print("[Strategist]   🤖 Calling LLM...")

            # Build system prompt from atomic components
            system_prompt = self.prompts.build(
                "strategist-cfo",
                components=[
                    "shared/persona/vestry-core-v1",
                    "shared/rules/json-output-strict",
                    "shared/rules/safety-rails-v1",
                ],
                fallback=STRATEGIST_CFO,
            )

            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=20480,
                temperature=0.2,  # Low temperature for consistent CFO persona
                json_mode=True,
            )
            print(
                f"[Strategist]   ✓ LLM response received ({time.time() - llm_start:.2f}s) - {len(completion)} chars"
            )

            # 4. Parse and Validate
            parse_start = time.time()
            print("[Strategist]   📊 Parsing response...")
            parsed_data = self._parse_json_block(completion)

            # Strong typing validation with Pydantic
            output = StrategistOutput(
                status=parsed_data.get("status", "ok"),
                advice=parsed_data.get("advice")
                or parsed_data.get("recommendation", "Review financials."),
                assessment=Assessment(
                    cash_flow_status=parsed_data.get("assessment", {}).get(
                        "cash_flow_status", "UNKNOWN"
                    ),
                    runway_status=parsed_data.get("assessment", {}).get(
                        "runway_status", "UNKNOWN"
                    ),
                    recommendation=parsed_data.get("assessment", {}).get(
                        "recommendation", "No data."
                    ),
                ),
                tactical_options=parsed_data.get("tactical_options", []),
                scout_data=scout,
                quant_data=quant,
                data_integrity_issues=issues,
            )
            print(
                f"[Strategist]   ✓ Parsed ({time.time() - parse_start:.2f}s) - status={output.status}"
            )

            total_time = time.time() - total_start
            print(f"[Strategist] ✅ synthesize() COMPLETE ({total_time:.2f}s)")

            return output.model_dump()

        except Exception as e:
            total_time = time.time() - total_start
            print(
                f"[Strategist] ❌ Synthesis Error after {total_time:.2f}s: {type(e).__name__}: {e}"
            )
            # Return structured fallback data on error
            return self._fallback_synthesize(scout, quant, issues).model_dump()

    async def close(self):
        await self.llm.close()

    def _fallback_synthesize(
        self, scout: dict, quant: dict, issues: list[str]
    ) -> StrategistOutput:
        """
        Deterministic fallback logic, must return a Pydantic object.
        """
        status = "ok"
        advice = "Review your financials."
        cf_status = "UNKNOWN"
        runway_status = "UNKNOWN"

        if "simulation" in quant:
            sim = quant["simulation"]
            sim_status = sim.get("status", "Unknown")
            runway_post = sim.get("runway_post_months", 0.0)

            if sim_status == "Safe":
                status = "ok"
                cf_status = "SAFE"
                runway_status = "HEALTHY"
                advice = f"✅ Green Light: Simulated expense is safe. Post-trip runway remains healthy at {runway_post} months."
            elif sim_status == "Warning":
                status = "warning"
                cf_status = "MANAGEABLE"
                runway_status = "TIGHT"
                advice = f"⚠️ Caution: This expense tightens your runway to {runway_post} months."
            else:
                status = "critical"
                cf_status = "STRAINED"
                runway_status = "CRITICAL"
                advice = f"🔴 High Risk: Runway drops to {runway_post} months."

        if issues:
            advice += " (Data Quality Issues Detected)"

        return StrategistOutput(
            status=status,
            advice=advice,
            assessment=Assessment(
                cash_flow_status=cf_status,
                runway_status=runway_status,
                recommendation=advice,
            ),
            tactical_options=[
                "Review expense necessity",
                "Check alternative funding sources",
            ],
            scout_data=scout,
            quant_data=quant,
            data_integrity_issues=issues,
        )

    def _parse_json_block(self, text: str) -> dict[str, Any]:
        """Parse JSON from LLM output with multiple fallback strategies."""
        if not text or not text.strip():
            print("[Strategist] Empty response from LLM")
            return {}

        # Strategy 1: Direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            print(f"[Strategist] Direct parse failed: {e}")

        # Strategy 2: Strip markdown code blocks
        clean_text = re.sub(
            r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE
        )
        try:
            return json.loads(clean_text)
        except json.JSONDecodeError as e:
            print(f"[Strategist] Clean parse failed: {e}")

        # Strategy 3: Extract JSON object with regex
        match = re.search(r"\{.*\}", text, flags=re.S)
        if match:
            json_str = match.group(0)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError as e:
                print(f"[Strategist] Regex extract failed: {e}")

                # Strategy 4: Try to repair truncated JSON
                repaired = self._repair_truncated_json(json_str)
                if repaired:
                    try:
                        result = json.loads(repaired)
                        print("[Strategist] JSON repair succeeded!")
                        return result
                    except json.JSONDecodeError:
                        pass

        print(
            f"[Strategist] All parse strategies failed. Raw output ({len(text)} chars):"
        )
        print(f"[Strategist] {text[:800]}...")
        return {}

    def _repair_truncated_json(self, text: str) -> str | None:
        """Attempt to repair truncated JSON by closing open brackets."""
        open_braces = text.count("{") - text.count("}")
        open_brackets = text.count("[") - text.count("]")

        if open_braces <= 0 and open_brackets <= 0:
            return None

        repaired = text.rstrip()

        # Remove trailing incomplete content
        for ending in [',"', ', "', ',"', ': "', ':"', '": "']:
            if ending in repaired:
                last_pos = repaired.rfind(ending)
                if last_pos > len(repaired) // 2:
                    repaired = repaired[:last_pos]
                    break

        # Close remaining brackets
        repaired = repaired.rstrip().rstrip(",")
        repaired += "]" * open_brackets + "}" * open_braces

        print(
            f"[Strategist] Attempted JSON repair: added {open_brackets}x']' and {open_braces}x'}}'"
        )
        return repaired
