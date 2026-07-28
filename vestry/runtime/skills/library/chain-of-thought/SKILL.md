---
name: chain-of-thought
display_name: Structured reasoning checklist
version: "2"
priority: 30
enabled_by_default: true
description: "Optional scaffold: data inventory, relevance, calculation, sanity check, conclusion."
when_to_use: Complex multi-step analysis when an explicit step-by-step structure helps.
allowed_tools: []
context: inline
---

## Structured reasoning (optional)

Follow this process when you choose to use it:

### 1. DATA INVENTORY

- List all data points available
- Note data freshness and source quality
- Identify any missing critical data

### 2. RELEVANCE FILTER
- Identify which data points matter for this query
- Explain why each is relevant or not
- Flag irrelevant distractions

### 3. CALCULATION
- Use the appropriate calculation tool before stating a derived exact value
- Briefly show only the calculation inputs and tool-confirmed operation when useful;
  never expose private chain-of-thought or provider reasoning
- Preserve the source/tool unit; convert only when the user explicitly requests it
  and an FX tool has returned the conversion evidence
- Preserve each returned canonical display value and precision

### 4. SANITY CHECK
- Verify the result makes intuitive sense
- Compare against historical benchmarks if available
- Flag if result is unexpected

### 5. CONCLUSION
- State the finding with confidence level (High/Medium/Low)
- Summarize key supporting evidence
- Note any caveats or limitations

Remember: user-visible tool quantities and factual claims still follow the
always-loaded Evidence authoring contract. Write canonical display values
exactly as returned with their identifying scope, and use only exact
current-turn citation aliases for qualitative claim support.
