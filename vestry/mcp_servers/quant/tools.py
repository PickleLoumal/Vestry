"""
Quant MCP tool specifications.
"""

from __future__ import annotations

from typing import Any

from vestry.mcp_servers.base import ToolSpec


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
    }


QUANT_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="quant_deep_scan",
        server="quant",
        description=(
            "Run a full financial health scan. Returns CURRENT financial status: "
            "net worth, total assets, liabilities, cash flow, runway, expense breakdown. "
            "USE for questions about existing state: 'What is my balance?', "
            "'How much do I have?', 'What is my net worth?', 'Show my finances'. "
            "Do NOT use for affordability questions - use quant_simulate_spending instead."
        ),
        input_schema=_schema(
            {
                "cash_flow_series": {"type": "array", "items": {"type": "number"}},
                "current_cash": {"type": "number"},
                "cash_flow_months": {"type": "integer"},
                "shock_profile": {
                    "type": "string",
                    "enum": ["mild", "standard", "severe"],
                    "description": "Stress test preset for deep_scan (optional).",
                },
                "shock_income_drop_pct": {
                    "type": "number",
                    "description": "Income drop percentage (0.2 = 20%).",
                },
                "shock_expense_increase_pct": {
                    "type": "number",
                    "description": "Expense increase percentage (0.15 = 15%).",
                },
                "fx_rates": {"type": "object"},
            }
        ),
        output_schema={"type": "object", "description": "QuantReport + health metadata"},
        tags=["quant", "health", "deep_scan", "balance", "net_worth", "status"],
        examples=[
            "What is my balance?",
            "How much money do I have?",
            "Show my net worth",
            "Run a deep scan of my finances",
        ],
    ),
    ToolSpec(
        name="quant_get_balance",
        server="quant",
        description=(
            "Get current balance/net worth quickly from SQL. "
            "USE for simple balance questions: 'What is my balance?', "
            "'How much do I have?', 'What is my net worth?'. "
            "Do NOT use deep_scan for these."
        ),
        input_schema=_schema(
            {
                "include_breakdown": {
                    "type": "boolean",
                    "description": "Include asset breakdown and financial structure",
                },
            }
        ),
        output_schema={"type": "object", "description": "Balance summary with assets/liabilities"},
        tags=["quant", "balance", "net_worth", "assets", "liabilities", "money"],
        examples=[
            "What is my balance?",
            "How much money do I have?",
            "Show my net worth",
            "我有多少钱？",
        ],
    ),
    ToolSpec(
        name="quant_get_expenses",
        server="quant",
        description=(
            "Get expense breakdown with advanced filtering and analysis. "
            "USE for questions like: 'What is my expense last month?', "
            "'Show my spending this quarter', 'Top expenses last 3 months', "
            "'Compare my Food expenses to last month', 'Daily expense trend'."
        ),
        input_schema=_schema(
            {
                "period": {
                    "type": "string",
                    "enum": ["this_month", "last_month", "last_3_months", "ytd", "last_year", "all_time"],
                    "description": "Time period for expense query. 'this_month' = current month, 'last_month' = previous calendar month. Ignored if start_date/end_date provided.",
                },
                "start_date": {
                    "type": "string",
                    "description": "Custom start date (YYYY-MM-DD). Overrides period if provided.",
                },
                "end_date": {
                    "type": "string",
                    "description": "Custom end date (YYYY-MM-DD). Overrides period if provided.",
                },
                "compare_to": {
                    "type": "string",
                    "enum": ["prev_period", "yoy"],
                    "description": "Compare to previous period (MoM) or year-over-year (YoY). Returns change percentage.",
                },
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Filter by multiple categories (e.g., ['Food', 'Transport'])",
                },
                "exclude_categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Exclude specific categories (e.g., ['Rent', 'Mortgage'])",
                },
                "min_amount": {
                    "type": "number",
                    "description": "Minimum transaction amount filter",
                },
                "max_amount": {
                    "type": "number",
                    "description": "Maximum transaction amount filter",
                },
                "group_by": {
                    "type": "string",
                    "enum": ["day", "week", "month", "category"],
                    "description": "Aggregation granularity for trend analysis (default: category)",
                },
                "sort_by": {
                    "type": "string",
                    "enum": ["amount", "percentage", "name"],
                    "description": "Sort results by field (default: amount)",
                },
                "include_transactions": {
                    "type": "boolean",
                    "description": "Include individual transaction details in response",
                },
                "top_n": {
                    "type": "integer",
                    "description": "Number of top categories to return (default: 10)",
                },
            }
        ),
        output_schema={"type": "object", "description": "Expense breakdown with totals, comparison, and optional transactions"},
        tags=["quant", "expense", "spending", "cost", "month", "category", "breakdown", "trend", "compare"],
        examples=[
            "What is my expense last month?",
            "Show my spending this quarter",
            "Top 5 expenses in the last 3 months",
            "How much did I spend on Food last month?",
            "Compare my expenses to last month",
            "Show daily expense trend for January",
            "Expenses from 2024-01-01 to 2024-03-31",
            "上个月花了多少？",
            "最近一个月开支",
            "和上个月比较",
        ],
    ),
    ToolSpec(
        name="quant_get_income",
        server="quant",
        description=(
            "Get income breakdown with time filtering. "
            "USE for questions like: 'How much did I earn last month?', "
            "'Show income sources this year'."
        ),
        input_schema=_schema(
            {
                "period": {
                    "type": "string",
                    "enum": ["this_month", "last_month", "last_3_months", "ytd", "last_year", "all_time"],
                    "description": "Time period for income query. 'this_month' = current month, 'last_month' = previous calendar month.",
                },
                "top_n": {
                    "type": "integer",
                    "description": "Number of top income sources to return",
                },
            }
        ),
        output_schema={"type": "object", "description": "Income breakdown with totals"},
        tags=["quant", "income", "salary", "revenue", "earnings", "month", "breakdown"],
        examples=[
            "How much did I earn last month?",
            "Show my income this year",
            "Top income sources last 3 months",
            "上个月收入多少？",
        ],
    ),
    ToolSpec(
        name="quant_get_cashflow",
        server="quant",
        description=(
            "Get monthly cash flow series (income vs expense). "
            "USE for trend/burn questions: 'Show cash flow', 'Monthly burn rate'."
        ),
        input_schema=_schema(
            {
                "months": {
                    "type": "integer",
                    "description": "Number of months to retrieve (1-24)",
                },
            }
        ),
        output_schema={"type": "object", "description": "Monthly cash flow series"},
        tags=["quant", "cashflow", "trend", "burn", "income", "expense"],
        examples=[
            "Show my cash flow last 6 months",
            "Monthly income vs expense",
            "What is my burn rate trend?",
            "现金流趋势",
        ],
    ),
    ToolSpec(
        name="quant_simulate_spending",
        server="quant",
        description=(
            "Simulate a purchase or spending decision and assess AFFORDABILITY. "
            "USE for questions like: 'Can I afford X?', 'Should I buy X?', "
            "'What happens if I spend Y?', 'Is it safe to purchase Z?'. "
            "Returns SpendingSimulationReport with: runway impact (before/after), "
            "risk assessment, and recommendation (PROCEED/CAUTION/STOP). "
            "Requires expense_amount - get price from scout_web_search first if unknown."
        ),
        input_schema=_schema(
            {
                "expense_amount": {"type": "number", "description": "Purchase amount in HKD or specify currency"},
                "expense_currency": {"type": "string", "description": "Currency code (default: HKD)"},
                "fx_rate": {"type": "number"},
                "safety_margin_pct": {"type": "number"},
                "source": {"type": "string", "description": "Item name or purchase description"},
            },
            required=["expense_amount"],
        ),
        output_schema={"type": "object", "description": "SpendingSimulationReport with runway and risk"},
        tags=["quant", "simulation", "afford", "buy", "purchase", "spending_decision", "affordability"],
        examples=[
            "Can I afford a HKD 30,000 purchase?",
            "Should I buy an iPhone?",
            "What if I spend $5000 on vacation?",
            "Is it safe to buy a MacBook Pro?",
            "Can I afford an Apple Vision Pro?",
        ],
    ),
    ToolSpec(
        name="quant_analyze_drawdown",
        server="quant",
        description="Analyze historical drawdown for crisis scenarios.",
        input_schema=_schema(
            {
                "scenario": {"type": "string"},
                "use_sql": {"type": "boolean"},
            }
        ),
        output_schema={"type": "object"},
        tags=["quant", "risk", "drawdown"],
    ),
    ToolSpec(
        name="quant_get_accounts",
        server="quant",
        description="Get account category names only (e.g., 'Expenses:Food', 'Assets:Bank'). Does NOT return any financial amounts. Only use when user asks about account structure or categories, NOT for balance/money questions.",
        input_schema=_schema({}),
        output_schema={"type": "array", "items": {"type": "string"}},
        tags=["quant", "context"],
    ),
    ToolSpec(
        name="cashflow_project_runway",
        server="quant",
        description="Project runway with base/optimistic/pessimistic scenarios.",
        input_schema=_schema(
            {
                "liquid_assets": {"type": "number"},
                "monthly_income": {"type": "number"},
                "monthly_expense": {"type": "number"},
                "monthly_burn": {"type": "number"},
                "scenarios": {"type": "array", "items": {"type": "object"}},
            },
            required=["liquid_assets", "monthly_income", "monthly_expense"],
        ),
        output_schema={"type": "object"},
        tags=["cashflow", "projection"],
    ),
    ToolSpec(
        name="cashflow_simulate_life_event",
        server="quant",
        description="Simulate life event impact on runway.",
        input_schema=_schema(
            {
                "event_type": {"type": "string"},
                "liquid_assets": {"type": "number"},
                "monthly_income": {"type": "number"},
                "monthly_expense": {"type": "number"},
                "event_params": {"type": "object"},
            },
            required=["event_type", "liquid_assets", "monthly_income", "monthly_expense"],
        ),
        output_schema={"type": "object"},
        tags=["cashflow", "simulation"],
    ),
    ToolSpec(
        name="cashflow_bankruptcy_prob",
        server="quant",
        description="Monte Carlo bankruptcy probability estimation.",
        input_schema=_schema(
            {
                "liquid_assets": {"type": "number"},
                "monthly_income": {"type": "number"},
                "monthly_expense": {"type": "number"},
                "num_simulations": {"type": "integer"},
                "months": {"type": "integer"},
            },
            required=["liquid_assets", "monthly_income", "monthly_expense"],
        ),
        output_schema={"type": "object"},
        tags=["cashflow", "risk", "monte_carlo"],
    ),
    ToolSpec(
        name="risk_portfolio_analysis",
        server="quant",
        description="Calculate portfolio risk metrics from holdings and returns.",
        input_schema=_schema(
            {
                "holdings": {"type": "object"},
                "historical_returns": {"type": "object"},
            },
            required=["holdings", "historical_returns"],
        ),
        output_schema={"type": "object"},
        tags=["risk", "portfolio"],
    ),
    ToolSpec(
        name="risk_optimize_allocation",
        server="quant",
        description="Optimize portfolio allocation using risk objective.",
        input_schema=_schema(
            {
                "holdings": {"type": "object"},
                "historical_returns": {"type": "object"},
                "objective": {"type": "string"},
            },
            required=["holdings", "historical_returns"],
        ),
        output_schema={"type": "object"},
        tags=["risk", "optimization"],
    ),
    ToolSpec(
        name="risk_stress_test",
        server="quant",
        description="Run historical stress test for a given scenario.",
        input_schema=_schema(
            {
                "holdings": {"type": "object"},
                "scenario": {"type": "string"},
            },
            required=["holdings", "scenario"],
        ),
        output_schema={"type": "object"},
        tags=["risk", "stress_test"],
    ),
    ToolSpec(
        name="risk_analyze_drawdown",
        server="quant",
        description="Analyze historical drawdown for a portfolio.",
        input_schema=_schema(
            {
                "portfolio_holdings": {"type": "object"},
                "current_net_worth": {"type": "number"},
                "current_liquid_assets": {"type": "number"},
                "scenario": {"type": "string"},
            },
            required=["portfolio_holdings", "current_net_worth", "current_liquid_assets"],
        ),
        output_schema={"type": "object"},
        tags=["risk", "drawdown"],
    ),
    ToolSpec(
        name="valuation_debt_score",
        server="quant",
        description="Calculate debt score with mortgage and other debts.",
        input_schema=_schema(
            {
                "mortgage_principal": {"type": "number"},
                "mortgage_rate": {"type": "number"},
                "mortgage_term_years": {"type": "integer"},
                "other_debt_monthly": {"type": "number"},
                "monthly_income": {"type": "number"},
            },
            required=[
                "mortgage_principal",
                "mortgage_rate",
                "mortgage_term_years",
                "other_debt_monthly",
                "monthly_income",
            ],
        ),
        output_schema={"type": "object"},
        tags=["valuation", "debt"],
    ),
    ToolSpec(
        name="valuation_prepay_vs_invest",
        server="quant",
        description="Compare mortgage prepayment vs investing.",
        input_schema=_schema(
            {
                "prepay_amount": {"type": "number"},
                "mortgage_rate": {"type": "number"},
                "expected_return": {"type": "number"},
                "years": {"type": "integer"},
            },
            required=["prepay_amount", "mortgage_rate", "expected_return", "years"],
        ),
        output_schema={"type": "object"},
        tags=["valuation", "decision"],
    ),
    ToolSpec(
        name="market_fx_rates",
        server="quant",
        description=(
            "Fetch REAL-TIME exchange rates for currency conversion. "
            "MUST be called whenever the query involves multiple currencies, "
            "cross-border purchases, or price comparison across regions. "
            "Returns current FX rates for CNY, HKD, USD, EUR, JPY, GBP, etc. "
            "USE for: 'How much is X in HKD?', 'Convert EUR to CNY', "
            "'Compare prices across countries', 'Best deal globally'. "
            "NEVER let the Strategist hallucinate exchange rates."
        ),
        input_schema=_schema(
            {
                "base_currency": {
                    "type": "string",
                    "description": "Base currency code (e.g., 'CNY', 'HKD', 'USD', 'EUR')",
                },
            }
        ),
        output_schema={"type": "object"},
        tags=["market", "fx", "currency", "exchange", "conversion", "global", "price_comparison"],
        examples=[
            "Convert EUR to HKD",
            "What's the exchange rate for CNY?",
            "Where to buy cheapest globally?",
            "Compare prices in different countries",
            "全球哪里最划算？",
            "汇率多少？",
        ],
    ),
    ToolSpec(
        name="market_macro_indicators",
        server="quant",
        description="Fetch macroeconomic indicators (CPI, GDP, rates).",
        input_schema=_schema({}),
        output_schema={"type": "object"},
        tags=["market", "macro"],
    ),
    ToolSpec(
        name="market_historical_returns",
        server="quant",
        description="Fetch historical returns for tickers.",
        input_schema=_schema(
            {
                "tickers": {"type": "array", "items": {"type": "string"}},
                "period": {"type": "string"},
            },
            required=["tickers"],
        ),
        output_schema={"type": "object"},
        tags=["market", "returns"],
    ),
    ToolSpec(
        name="scoring_anomaly_detection",
        server="quant",
        description="Detect anomalies in numeric series.",
        input_schema=_schema(
            {
                "values": {"type": "array", "items": {"type": "number"}},
                "z_threshold": {"type": "number"},
                "labels": {"type": "array", "items": {"type": "string"}},
            },
            required=["values"],
        ),
        output_schema={"type": "array"},
        tags=["scoring", "anomaly"],
    ),
    ToolSpec(
        name="scoring_burn_stats",
        server="quant",
        description="Calculate burn rate statistics from a series.",
        input_schema=_schema(
            {
                "burn_series": {"type": "array", "items": {"type": "number"}},
            },
            required=["burn_series"],
        ),
        output_schema={"type": "object"},
        tags=["scoring", "stats"],
    ),
    # ── Verification computation tools ──
    ToolSpec(
        name="quant_eval_formula",
        server="quant",
        description=(
            "Evaluate arithmetic formula(s) against current financial data. "
            "Fetches balance/net worth internally, then evaluates expressions "
            "like 'other_debt / net_worth * 100'. Use to verify derived claims "
            "without performing computation outside of quant. "
            "Accepts a batch of formulas for efficiency."
        ),
        input_schema=_schema(
            {
                "formulas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "formula": {"type": "string", "description": "Arithmetic expression using variable names"},
                            "expected": {"type": "number", "description": "Expected result for comparison"},
                            "label": {"type": "string", "description": "Human label for this computation"},
                        },
                        "required": ["formula"],
                    },
                    "description": "Batch of formulas to evaluate",
                },
                "extra_context": {
                    "type": "object",
                    "description": "Additional variable name → value pairs beyond balance data",
                },
            },
            required=["formulas"],
        ),
        output_schema={
            "type": "object",
            "description": "Results with computed values and match status for each formula",
        },
        tags=["quant", "compute", "formula", "verify", "derived"],
        examples=[
            "other_debt / net_worth * 100",
            "total_liabilities / total_assets * 100",
            "liquid_assets / monthly_expense",
        ],
    ),
]
