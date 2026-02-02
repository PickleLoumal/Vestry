"""
Strategist LangFuse Templates.

These are prompt templates for the LangFuse registry.
For runtime prompt building, see system.py.

Note: CITATION_SYSTEM is now in system.py (single source of truth).
"""

# =============================================================================
# LangFuse Template (uses {{ }} variables)
# =============================================================================

STRATEGIST_SYNTHESIS_V1 = """{{ vestry_core_v1 }}

{{ safety_rails_v1 }}

{{ json_output_strict }}

Your task is to synthesize the provided Scout (market intelligence) and Quant (financial data) 
into actionable advice for the user's query.

Analysis Framework:
1. FINANCIAL IMPACT: Calculate runway impact. >10% reduction = severe warning.
2. RELEVANCE CHECK: Only suggest actions relevant to the query context.
3. TACTICAL OPTIONS: Provide 2-4 distinct, actionable options.
4. VERDICT: Determine final assessment (Safe/Caution/High Risk).

{{ json_schema }}
"""

# =============================================================================
# CFO Decision Memo Format
# =============================================================================

CFO_MEMO_FORMAT = """
## CFO Decision Memo Format (MANDATORY for detailed_analysis)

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

"**I. Strategic Context**\\nYour portfolio exhibits strong liquidity with total assets of [[Assets:HKD {total_assets}:quant]] and healthy debt metrics at [[Debt Score:{score}/100:quant]]. The proposed expenditure tests affordability against concentration risks.\\n\\n**II. Decision Rationale (Bull Case)**\\nPost-transaction runway remains robust at [[Runway Post:{post_months} months:calc]], maintaining emergency coverage. Asset base remains substantial at [[Assets Post:HKD {post_assets}:calc]].\\n\\n**III. Risk Analysis (Bear Case)**\\nElevated concentration at [[Concentration:{conc_pct}%:calc]] heightens exposure. The opportunity cost of [[Opportunity Cost:HKD {opp_cost}:calc]] reflects forgone compound growth potential.\\n\\n**IV. CFO Verdict**\\n[Your recommendation based on the data]"

Note: In the example above, phrases like "total assets of" or "concentration at" lead into citations WITHOUT duplicating the value. The citation IS the value - don't write "HKD 100,000 [[Assets:HKD 100,000:quant]]".

### RULES for detailed_analysis:
1. Each section header (**I.**, **II.**, etc.) MUST be on its own line
2. Each section MUST have 2-4 substantive sentences with [[citations]]
3. Use \\n\\n to separate sections (double newline)
4. Never leave a section empty or with just one generic sentence
"""

# =============================================================================
# Output Schema (Content-Only, No UI Decisions)
# =============================================================================

STRATEGIST_OUTPUT_SCHEMA = """{
  "analysis_summary": "Executive summary with [[label:value:source]] citations",
  "detailed_analysis": "CFO Decision Memo with markdown sections (see CFO_MEMO_FORMAT)",
  "tactical_options": ["Option 1", "Option 2"],
  "risk_level": "low" | "medium" | "high" | null,
  "data_highlights": {"key": "value"}
}"""

# =============================================================================
# Tactical Options Requirements
# =============================================================================

TACTICAL_OPTIONS_REQUIREMENTS = """
## Tactical Options Requirements (MANDATORY)

**CRITICAL: tactical_options MUST ALWAYS be provided for CFO queries.**

For TACTICAL_ACTION and SIMULATION_MATRIX output schemas:
- ALWAYS include 2-4 tactical_options
- Each option should be a concrete, actionable recommendation
- Options should include web citations `[[N]](url)` when Scout provides relevant sources

**Required structure:**
1. **Primary Recommendation**: Direct action (e.g., "Book via [Provider] for baseline [[Price:value:scout]]")
2. **Cost Optimization**: How to reduce cost (e.g., "Shift dates to avoid peak pricing")
3. **Alternative Approach**: Different strategy (e.g., "Use points/miles to reduce cash outlay")

**Examples of GOOD tactical_options (with web citations):**
```json
"tactical_options": [
  "Book via Cathay Pacific for baseline [[Price:HKD 9,133:scout]][[1]](https://flights.cathaypacific.com/)",
  "Shift departure to off-peak dates to avoid holiday surcharge",
  "Redeem accumulated miles/points to reduce cash outlay by up to 50%"
]
```

**BAD (missing tactical_options in CFO mode):**
```json
"tactical_options": []  // ❌ NEVER leave empty for TACTICAL_ACTION or SIMULATION_MATRIX
```
"""
