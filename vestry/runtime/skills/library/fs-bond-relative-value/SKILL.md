---
name: fs-bond-relative-value
display_name: Bond relative value
domain: finance
version: "6"
priority: 52
description: "Compare bonds on an evidenced, like-for-like basis using public terms, prices, curves, peers, and traceable Python calculations."
when_to_use: "Use for bond richness or cheapness, peer spread comparison, curve-relative value, duration and convexity stress, or relative-value screening."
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

# Bond relative value

Define the target and comparison universe before calculating. Require each
bond's issuer, seniority, security, currency, coupon, maturity, option features,
price basis, yield convention, as-of time, and source for every field used.
Compare instruments only after disclosing material differences in credit,
liquidity, structure, tax treatment, and currency.

Use `web_search` for public offering documents, regulator or exchange records,
issuer disclosures, benchmark curves, evaluated prices, and comparable-bond
observations, preferring primary sources. Use `market_quote_history` only when a
listed symbol exists for the exact instrument or a clearly labeled benchmark;
do not pass an unsupported bond identifier or treat an ETF price as a bond
yield. Use `market_fx_rates` only for current provider-backed conversions, and
`market_macro_indicators` only for explicitly requested current macro context.
If exact price, terms, or comparable curve data cannot be sourced, keep the
corresponding metric unavailable rather than filling it with a sector proxy.

Compute matched-maturity spreads from same-date yield references with `vql_query`.
Use `analysis_exec` for cash-flow schedules, yield under an explicit convention,
duration, convexity, peer dispersion, historical
percentiles, and rate or spread scenarios. A G-spread needs a same-date,
same-currency government curve; a Z-spread needs a full spot curve; OAS needs an
explicit option model and volatility inputs. Never relabel a simpler spread as
one of these. A residual versus a credit curve is an analytical difference, not
proof of liquidity value or mispricing. Historical z-scores require an actual
repeat-observation spread series on a consistent basis.

Include the spread
move or assumption that would reverse the assessment. Do not give false
precision or an unconditional trade call when source dates, conventions, or
bond structures are not comparable.
