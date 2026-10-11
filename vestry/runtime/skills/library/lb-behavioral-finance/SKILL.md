---
name: lb-behavioral-finance
display_name: Behavioral finance
domain: investing
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
