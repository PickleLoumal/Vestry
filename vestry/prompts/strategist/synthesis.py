"""
Strategist Synthesis Prompt.

v4.0 Architecture:
- Strategist receives output_schema from taxonomy and generates content only
- System prompt is built dynamically in StrategistAgent._build_system_prompt()
- This file contains prompt components for the LangFuse registry
"""

# =============================================================================
# Component-Based Prompt for LangFuse
# =============================================================================

# Used for component composition via PromptAssembler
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
# Citation System (CRITICAL - STRICT FORMAT)
# =============================================================================

CITATION_SYSTEM = """
## Inline Citation System (CRITICAL - STRICT FORMAT)

### WHAT TO CITE (Only NUMERIC values):
- ✅ Money amounts: `[[Assets:HKD 3.48M:quant]]`
- ✅ Time periods: `[[Runway:72.5 months:quant]]`
- ✅ Percentages: `[[S&P 500 YTD:+15%:scout]]`
- ✅ Scores/ratios: `[[Debt Score:100/100:quant]]`

### WHAT NOT TO CITE (Plain text - NEVER use citation format):
- ❌ Descriptive text: "strong liquidity" (NOT `[[strong liquidity:quant]]`)
- ❌ Non-numeric concepts: "healthy debt metrics" (NOT `[[healthy debt metrics:quant]]`)
- ❌ Parenthetical notes: "(source: HKD100000)" - WRONG! Use `[[Amount:HKD 100,000:quant]]`
- ❌ Bare source references: Just write plain text, don't cite non-numbers

### Citation Format: `[[label:value:source]]`

**Structure (ALL 3 PARTS REQUIRED):**
- `label`: What the value represents (e.g., "Net Worth", "Runway", "Amount")
- `value`: The actual NUMBER with currency/unit (e.g., "HKD 3.48M", "12 months", "+15%")
- `source`: MUST be exactly one of: `quant`, `calc`, `scout` (lowercase)

### Source Types:
| Source | When to Use | Label Examples |
|--------|-------------|----------------|
| `quant` | Raw data from user's ledger | Net Worth, Assets, Liabilities, Runway, Burn Rate |
| `calc` | Values YOU calculate/derive | Opportunity Cost, Post-Expense, % Change, Projection |
| `scout` | Data from market/web search | Price, Rate, Market Value |

### ✅ CORRECT Examples:
- `[[Net Worth:HKD -3.66M:quant]]` - raw ledger data
- `[[Runway:72.5 months:quant]]` - raw ledger metric
- `[[Opportunity Cost:HKD 61,965:calc]]` - calculated value
- `[[Post-Expense Assets:HKD 3.11M:calc]]` - derived calculation
- `[[Price:HKD 8,599:scout]]` - product price from web

### ❌ WRONG - DO NOT USE:
- `[[HKD 3.48M:quant]]` - MISSING label
- `[[112:scout]]` - MISSING label (should be `[[Article Number:112:scout]]`)
- `(source: HKD100000)` - WRONG format! Use `[[Amount:HKD 100,000:quant]]`
- `[[strong liquidity:quant]]` - NOT numeric, don't cite
- `[1]` - bare citations not allowed inline

## Web Source Citations

When citing web sources with URLs, use: `[[N]](url)`
Example: "The iPhone 16 Pro is priced at [[Price:HKD 8,599:scout]][[1]](https://www.apple.com/shop/buy-iphone)"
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

### Example detailed_analysis:

"**I. Strategic Context**\\nYour portfolio exhibits strong liquidity with [[Assets:HKD 3.48M:quant]] and healthy debt metrics at [[Debt Score:100/100:quant]]. The proposed expenditure tests affordability against concentration risks.\\n\\n**II. Decision Rationale (Bull Case)**\\nPost-transaction runway remains robust at [[Runway Post:67.9 months:calc]], maintaining over five years of emergency coverage. Asset base remains substantial at [[Assets Post:HKD 3.45M:calc]].\\n\\n**III. Risk Analysis (Bear Case)**\\nElevated [[Concentration:0.9%:calc]] heightens exposure. The [[Opportunity Cost:HKD 61,965:calc]] reflects forgone compound growth potential.\\n\\n**IV. CFO Verdict**\\nApprove this expenditure - it meets all quantitative thresholds."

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
