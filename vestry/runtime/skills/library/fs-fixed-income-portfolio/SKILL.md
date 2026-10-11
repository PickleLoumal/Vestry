---
name: fs-fixed-income-portfolio
display_name: Fixed-income portfolio
domain: finance
version: "4"
priority: 52
description: "Review a fixed-income portfolio from evidenced holdings, public bond facts, canonical market reads, and traceable Python calculations."
when_to_use: "Use for bond-portfolio composition, yield and duration exposure, DV01, cash-flow ladders, benchmark comparison, or rate-stress analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Fixed-income portfolio

Establish the portfolio as-of date, reporting currency, benchmark, and complete
holding inputs before calculating. Each holding needs an identifier, par or
quantity, currency, price or market value, and any metric used later. Coupon,
maturity, yield convention, duration, convexity, rating, sector, and embedded
options remain unavailable until they are supplied by the user or a cited
public source. Never infer bond terms from a ticker or issuer name.

Use `market_quote_history` for listed bond, fund, futures, or benchmark symbols
and the widest required price window. It is not an individual-bond pricing
engine and a fund price is not a yield. Use `market_fx_rates` only for current
provider-backed currency conversion, and `market_macro_indicators` only when the
user asks for current macro context. Use `web_search` for dated issuer,
regulator, exchange, offering-document, benchmark, and fund facts, preferring
primary sources. If a required bond observation cannot be sourced, mark that
holding or metric unavailable instead of substituting a proxy.

Use `analysis_exec` to calculate market values, weights, weighted yield or
duration, additive DV01, convexity exposure, concentration, maturity ladders,
cash-flow waterfalls, benchmark differences, and explicit stress scenarios.
Weight yield, duration, and convexity by evidenced market value; aggregate DV01
by summing same-currency holding DV01 and convert only with an evidenced FX
rate. Reprice from full terms and cash flows when available; otherwise label a
duration/convexity stress as an approximation. Do not average ratings as though
they were cardinal numbers. Keep actual observations, user assumptions,
calculated outputs, and model-selected illustrative shocks distinct.

Report portfolio scope and availability first, then supported summary metrics,
composition, cash-flow schedule, benchmark comparison, stress results, and the
largest evidence gaps. Put date, currency, unit, and calculation basis beside
every quantitative conclusion. Do not issue a buy/sell conclusion from partial
pricing, unmatched dates, or an incomplete holding frontier.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.