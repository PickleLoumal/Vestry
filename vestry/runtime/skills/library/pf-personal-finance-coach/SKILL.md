---
name: pf-personal-finance-coach
display_name: Personal finance coach
domain: personal_finance
version: "10"
priority: 80
description: "Translate verified household finances and explicit goals into evidence-backed planning options."
when_to_use: "Household planning choices and financial behavior."
allowed_tools:
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Personal finance coach

Before applying this Skill, call `Skill` again with
`{"skill":"pf-personal-finance-coach","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Start from the user's stated objective and the narrowest canonical financial reads.
Use `web_search` for current laws, tax limits, rates, or research, preferring
government and primary academic sources. For tax, legal or regulated investment
questions, establish the applicable jurisdiction and eligibility before assessing
the user's options.

Use `vql_query` for savings rates, contribution gaps and allocation comparisons.
For a fixed-rate loan or savings plan, use VQL pmt, nper, pv or fv with the payment cadence
and cash-flow signs. Use `analysis_exec` for variable-rate paths and conditional withdrawals. Use
ranges when uncertain inputs materially affect the result.
