---
name: lb-behavioral-finance
display_name: Behavioral finance
version: "2"
priority: 46
description: "Assess behavioral-finance hypotheses against verified price history and cited events."
when_to_use: "Use for overreaction, underreaction, anchoring, herding, disposition effect, momentum, or reversal questions."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Behavioral finance

## Required domain method

Read [domain-method.md](domain-method.md) before evaluating a behavioral
hypothesis. It is mandatory and owns bias definitions, event-study calculations,
validation, alternative explanations, limitations, and evidence output.

Frame a behavioral explanation as a hypothesis, not a diagnosis. Fetch the
relevant price window with `market_quote_history`; use `web_search` for the dated
event, disclosure, or news context. Use `analysis_exec` for event-window returns,
momentum/reversal comparisons, drawdown, or benchmark-relative observations.

Report what the evidence supports, plausible alternative explanations, and which
sentiment or volume inputs are unavailable. Never infer an individual investor's
psychology from price data alone.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. read each
input with `$VESTRY_DATA_DIR`; publish answerable results with
`$VESTRY_RESULTS_PATH` including unit, currency when applicable, precision, rounding, and
`scope_relation="comparison"` for intentional cross-scope work. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue a running
execution with `analysis_write`.

If a required observation is unavailable, say so and narrow the conclusion.
Never substitute an uncited value, a stale profile claim, or a model estimate.
