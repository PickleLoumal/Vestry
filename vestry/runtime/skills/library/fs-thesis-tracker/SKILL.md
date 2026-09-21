---
name: fs-thesis-tracker
display_name: Investment thesis tracker
version: "2"
priority: 52
description: "Create or update a falsifiable investment thesis from cited developments, canonical market observations, and explicit scorecard rules."
when_to_use: "Use for thesis creation, thesis checks, catalyst tracking, disconfirming-evidence review, conviction updates, or position-rationale summaries."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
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

Define three to five falsifiable pillars, the observation that would support or
invalidate each one, risks, catalysts, valuation premises, and decision rules.
Use analysis_exec to normalize new observations, calculate KPI and valuation
changes, compare them with the original expectations, update a rule-based
scorecard, and build the catalyst calendar. Do not let price movement alone
prove a fundamental thesis or change conviction through an undisclosed mental
score.

Return the immutable prior thesis summary, new-evidence log, pillar scorecard,
disconfirming evidence, valuation effect, catalyst calendar, current thesis
status, and the explicit condition for the next decision. The model may state
an evidence-based judgment but cannot update a portfolio or research database.
If requested, create a new structured Markdown, JSON, or workbook artifact for
the user to store.

## Analysis contract

Resolve searchable reads by exact name with tool_search and use_tool. Pass only
needed current-turn {name, selection, evidence_ref} inputs to analysis_exec,
using value for one canonical quantity or literal, record for its complete
evidence row, or result for the full immutable tool result. Read
$VESTRY_DATA_DIR and inspect anchor before comparison. Publish derived
changes, scores, valuation outputs, and returns with publish a value in `$VESTRY_RESULTS_PATH`, including unit,
currency where applicable, precision, rounding, and
scope_relation="comparison" for genuine cross-observation comparisons. The
runtime automatically binds the complete inherited data manifest and execution receipt.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use external
application, access a private research or portfolio system, or call providers
from Python.
