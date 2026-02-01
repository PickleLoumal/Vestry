"""
Strategist output mode registry.
"""

from __future__ import annotations

from dataclasses import dataclass

from vestry.presentation.schemas.contracts import ResponseType


@dataclass(frozen=True)
class OutputMode:
    """Output mode configuration for Strategist."""

    response_type: ResponseType
    instructions: str


OUTPUT_MODE_REGISTRY: dict[ResponseType, OutputMode] = {
    ResponseType.TACTICAL_ACTION: OutputMode(
        response_type=ResponseType.TACTICAL_ACTION,
        instructions="""
## Output Schema: TACTICAL_ACTION

You are generating content for a tactical action decision (RSU, affordability, investment).

### Requirements:
1. **analysis_summary**: 2-3 sentences with key numbers and verdict
2. **detailed_analysis**: REQUIRED - Full CFO Decision Memo (see format below)
3. **tactical_options**: REQUIRED - 2-4 concrete actionable options
4. **risk_level**: REQUIRED - "low", "medium", or "high"
5. **data_highlights**: Key metrics (concentration_ratio, opportunity_cost, etc.)

### CFO Decision Memo Format (MANDATORY for detailed_analysis)

Use EXACTLY this markdown structure with **bold section headers on their own line**:

```
**I. Strategic Context**
[2-3 sentences analyzing current financial position with [[citations]]]

**II. Decision Rationale (Bull Case)**
[3-4 sentences on why this decision could be positive, with [[citations]]]

**III. Risk Analysis (Bear Case)**
[3-4 sentences on risks and downsides, with [[citations]]]

**IV. CFO Verdict**
[1-2 sentences with clear recommendation]
```

### Example detailed_analysis (USE ACTUAL DATA VALUES, not these placeholders):
"**I. Strategic Context**\\nYour portfolio exhibits strong liquidity with [[Assets:HKD {total_assets}:quant]] and healthy debt metrics at [[Debt Score:{score}/100:quant]]. The proposed expenditure tests affordability against concentration risks.\\n\\n**II. Decision Rationale (Bull Case)**\\nPost-transaction runway remains robust at [[Runway Post:{post_months} months:calc]], maintaining emergency coverage. Asset base remains substantial at [[Assets Post:HKD {post_assets}:calc]].\\n\\n**III. Risk Analysis (Bear Case)**\\nElevated [[Concentration:{conc_pct}%:calc]] heightens exposure. The [[Opportunity Cost:HKD {opp_cost}:calc]] reflects forgone compound growth potential.\\n\\n**IV. CFO Verdict**\\n[Your recommendation based on the data]"
""",
    ),
    ResponseType.SIMULATION_MATRIX: OutputMode(
        response_type=ResponseType.SIMULATION_MATRIX,
        instructions="""
## Output Schema: SIMULATION_MATRIX

You are generating content for a simulation/comparison (buy vs rent, FIRE planning).

### Requirements:
1. **analysis_summary**: 2-3 sentences summarizing the trade-off with key numbers
2. **detailed_analysis**: REQUIRED - CFO Decision Memo comparing scenarios
3. **tactical_options**: REQUIRED - 2-4 strategic options
4. **risk_level**: REQUIRED based on simulation results
5. **data_highlights**: Key comparison metrics

### CFO Decision Memo Format (same as TACTICAL_ACTION):
```
**I. Strategic Context**
[Analysis of current position]

**II. Decision Rationale (Bull Case)**
[Why the proposed action is favorable]

**III. Risk Analysis (Bear Case)**
[Risks and concerns]

**IV. CFO Verdict**
[Clear recommendation]
```
""",
    ),
    ResponseType.DEEP_CONTEXT: OutputMode(
        response_type=ResponseType.DEEP_CONTEXT,
        instructions="""
## Output Schema: DEEP_CONTEXT

You are generating educational/explanatory content (concepts, eligibility checks).

### Requirements:
1. **analysis_summary**: 1-2 sentences explaining the concept with [[citations]] if applicable
2. **detailed_analysis**: Optional - deeper explanation if complex
3. **tactical_options**: Optional - related actions user can take
4. **risk_level**: Usually null unless there are risks to highlight
5. **data_highlights**: Relevant metrics or eligibility status
""",
    ),
    ResponseType.GENERAL_ADVICE: OutputMode(
        response_type=ResponseType.GENERAL_ADVICE,
        instructions="""
## Output Schema: GENERAL_ADVICE

You are generating general financial overview content.

### Requirements:
1. **analysis_summary**: 1 sentence for simple queries, 2-3 for complex, with [[citations]]
2. **detailed_analysis**: Optional - only if query is complex
3. **tactical_options**: Optional - general recommendations
4. **risk_level**: Optional
5. **data_highlights**: Key financial metrics

### Example format for net worth query (USE ACTUAL DATA VALUES):
analysis_summary: "Your operational capital is [[Operational NW:HKD {op_nw}:quant]] with [[Runway:{months} months:quant]] liquidity coverage. The negative headline net worth of [[Net Worth:HKD {net_worth}:quant]] is attributable to mortgage leverage on appreciating real estate."
""",
    ),
}


def get_output_mode(response_type: ResponseType) -> OutputMode:
    """Return output mode configuration with fallback."""
    return OUTPUT_MODE_REGISTRY.get(
        response_type,
        OUTPUT_MODE_REGISTRY[ResponseType.GENERAL_ADVICE],
    )
