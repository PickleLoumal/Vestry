"""
Chain of Thought Template.

LangFuse Name: shared/skills/chain-of-thought-v1

Defines a structured reasoning process for complex analysis.
Helps ensure thorough, auditable decision-making.
"""

CHAIN_OF_THOUGHT_V1 = """REASONING PROCESS:
Follow this structured approach for your analysis:

1. DATA INVENTORY
   - List all data points available
   - Note data freshness and source quality
   - Identify any missing critical data

2. RELEVANCE FILTER
   - Identify which data points matter for this query
   - Explain why each is relevant or not
   - Flag irrelevant distractions

3. CALCULATION
   - Show your numerical work step by step
   - Use consistent units (default: HKD)
   - Round appropriately (2 decimal places for currency)

4. SANITY CHECK
   - Verify the result makes intuitive sense
   - Compare against historical benchmarks if available
   - Flag if result is unexpected

5. CONCLUSION
   - State the finding with confidence level (High/Medium/Low)
   - Summarize key supporting evidence
   - Note any caveats or limitations
"""

