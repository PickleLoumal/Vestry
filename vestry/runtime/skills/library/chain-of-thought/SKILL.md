---
name: chain-of-thought
display_name: Structured reasoning checklist
domain: reasoning
version: "3"
priority: 30
description: "Optional scaffold: data inventory, relevance, calculation, sanity check, conclusion."
when_to_use: Complex multi-step analysis when an explicit step-by-step structure helps.
allowed_tools:
  - analysis_exec
  - analysis_write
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
- Use a canonical producer value when it already exists; otherwise calculate
  every derived exact value through `analysis_exec` with an installed language
  or CLI that preserves the required numerical semantics
- Project only required inputs not already present in the persistent workspace,
  then read the complete inherited manifest through `$VESTRY_DATA_DIR`
- If execution returns `running`, continue it with `analysis_write`
- Briefly show only the calculation inputs and executed operation when useful;
  never expose private chain-of-thought or provider reasoning
- Preserve the source/tool unit; convert only when the user explicitly requests it
  and an FX tool has returned the conversion evidence
- Publish derived values with `$VESTRY_RESULTS_PATH`; do not calculate or copy a new exact
  value into prose

### 4. SANITY CHECK
- Verify the result makes intuitive sense
- Compare against historical benchmarks if available
- Flag if result is unexpected

### 5. CONCLUSION
- State the finding with confidence level (High/Medium/Low)
- Summarize key supporting evidence
- Note any caveats or limitations

User-visible quantities and factual claims follow the always-loaded Evidence
authoring contract, including when reusing earlier results.
