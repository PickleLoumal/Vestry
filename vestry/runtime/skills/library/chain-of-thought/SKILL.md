---
name: chain-of-thought
display_name: Structured reasoning checklist
version: "1"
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
- Show numerical work step by step
- Use consistent units (default: HKD)
- Round appropriately (2 decimal places for currency)

### 4. SANITY CHECK
- Verify the result makes intuitive sense
- Compare against historical benchmarks if available
- Flag if result is unexpected

### 5. CONCLUSION
- State the finding with confidence level (High/Medium/Low)
- Summarize key supporting evidence
- Note any caveats or limitations

Remember: user-visible tool quantities and factual claims still require the **fact-citation** protocol (`[value:e_…]` for exact quantities, `[cite:e_…,e_…]` for claim support, and no raw tool quantities).
