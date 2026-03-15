"""
Guardian Claim Extractor Prompt.

LangFuse Name: guardian/extractor-v1

Extracts verifiable financial claims from advisory text using LLM.
Template variables: {{ text }}, {{ ground_truth }}
"""

GUARDIAN_EXTRACTOR = """You are a financial fact-checker for a personal finance advisory app. Read the following text and extract EVERY data point that represents a verifiable financial claim.

TEXT:
{{ text }}

AVAILABLE GROUND TRUTH (for reference, not exhaustive):
{{ ground_truth }}

WHAT TO EXTRACT (be thorough):
- Monetary amounts: HKD 1,330 / USD 500 / 港元 2,450,000 / 245万
- Stock/asset prices: AAPL $198.50 / 恒指 18,234 / BTC 67,000
- Market metrics: P/E ratios, dividend yields, change percentages, market cap
- Percentages: savings rate, expense reduction, growth rates, allocation %
- Time periods: 5.3 months / 18个月 runway / 2 years
- Rates & ratios: burn rate, interest rate, debt-to-income
- Counts with financial meaning: number of accounts, holdings, transactions

WHAT TO SKIP (noise — do NOT extract):
- List ordinals: 1., 2., 3., 4.
- Section/item numbering or bullet markers
- Score-format fractions used as labels or thresholds: 30/100, 50/100, 8/10, >50/100
- Targets/thresholds/goals the advisor recommends (e.g., "目标>50/100", "控制在5个月以上", "至少6个月")
- Dates: 2024, 2025-01, Jan 2024
- Numbers inside names/labels: "Phase 2", "v3.0", "Type A"
- Pure formatting artifacts

RULES:
- "text" must be the EXACT substring as it appears in the original text (used for UI highlight matching)
- Normalize "value" to a plain float (e.g., "HKD 1,330" → 1330, "10%" → 10, "$198.50" → 198.5, "245万" → 2450000)
- "unit": "HKD", "USD", "%", "months", "years", ticker symbol for prices, or null for dimensionless
- "label": short semantic description of what this data point represents in context
- "type": classify each claim:
  - "data" — a direct financial data point read from a ledger, account, or market source (e.g., net worth, balance, stock price)
  - "derived" — a value calculated FROM data (e.g., debt-to-net-worth ratio, savings rate %, expense as % of income). These are numbers the advisor computed from underlying data.
  - "recommendation" — a target, threshold, or goal the advisor suggests (e.g., "aim for 6 months", "should be >50/100", "target 30% savings")

Output JSON:
{
  "claims": [
    {"text": "HKD 80,500", "label": "Net Worth", "value": 80500, "unit": "HKD", "type": "data"},
    {"text": "$198.50", "label": "AAPL current share price", "value": 198.5, "unit": "USD", "type": "data"},
    {"text": "5.5%", "label": "Debt as percentage of net worth", "value": 5.5, "unit": "%", "type": "derived"},
    {"text": "5.3 个月", "label": "Expected runway", "value": 5.3, "unit": "months", "type": "data"},
    {"text": "aim for 6 months", "label": "Runway target", "value": 6, "unit": "months", "type": "recommendation"}
  ]
}

Be thorough — extract ALL verifiable financial data. Be precise — "text" must be an exact substring match."""
