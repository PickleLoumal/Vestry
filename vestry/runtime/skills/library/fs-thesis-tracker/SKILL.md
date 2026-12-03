---
name: fs-thesis-tracker
display_name: Investment thesis tracker
domain: finance
version: "6"
priority: 52
description: "Create or update a falsifiable investment thesis from cited developments, canonical market observations, and explicit scorecard rules."
when_to_use: "Use for thesis creation, thesis checks, catalyst tracking, disconfirming-evidence review, conviction updates, or position-rationale summaries."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Investment thesis tracker

Confirm company/security identity, long or short orientation, thesis as-of date,
investment horizon, original thesis version, valuation framework, decision
criteria, and the new information cutoff. A prior thesis, scorecard, target,
position, or stop condition must be supplied as current-turn evidence before it
can be described as existing state.

Use web_search for dated issuer, regulator, exchange, competitor, and material
industry developments. Use market_quote_history for aligned prices,
market_fx_rates for explicit currency conversion, and market_macro_indicators
only for a thesis premise that depends on a dated macro observation. Separate
source fact, management claim, market observation, user premise, and analyst
interpretation.

Define the decision-relevant falsifiable pillars, the observation that would support or
invalidate each one, risks, catalysts, valuation premises, and decision rules.
Use `vql_query` on comparable source observations to calculate KPI and valuation
changes, compare them with the original expectations, update a rule-based
scorecard, and build the catalyst calendar. Do not let price movement alone
prove a fundamental thesis or change conviction through an undisclosed mental
score.

The model may state
an evidence-based judgment but cannot update a portfolio or research database.
If requested, create a new structured Markdown, JSON, or workbook artifact for
the user to store.
