# US stock analysis domain method

## Scope and required inputs

- Resolve issuer, ticker, exchange, share class, as-of date, reporting and
  trading currency, requested horizon, analysis depth, peer set, and benchmark.
- Fundamental work requires complete comparable filings, notes, segments,
  diluted shares, capital allocation, and primary business/industry evidence.
  Technical work requires adjusted OHLCV history with corporate actions and
  enough warm-up data.
- Valuation requires method-specific forecast, balance-sheet, share, peer, and
  dated market inputs. Consensus, ownership, catalysts, and macro context require
  timestamped sources.
- Separate reported, adjusted, normalized, user-supplied, sourced expectation,
  and model values. Missing domains are omitted or labeled incomplete rather
  than being filled from generic screens.

## Canonical domain definitions

- Company overview states how the business earns money by segment, customer,
  geography, and value-chain position; it is not a promotional description.
- Fundamental quality covers competitive advantage, growth quality, margins,
  cash conversion, returns on capital, balance-sheet resilience, dilution, and
  capital allocation.
- Valuation is method-dependent and conditional. Relative multiples compare
  market pricing; intrinsic-value methods estimate a conditional value range.
- Technical evidence describes a dated price/volume series and declared
  indicator parameters. It does not override business evidence or predict price
  by itself.
- Thesis, counter-thesis, catalyst, monitoring item, and risk are separate:
  each has a mechanism and evidence.
- Cross-company comparison requires matched fiscal periods, currency, business
  mix, accounting definitions, and market date.

## Ordered analysis workflow

1. Confirm scope and depth; read the required companion resources for each
   requested analysis component.
2. Build company, segment, industry, moat, management, and current-event context
   from primary evidence.
3. Reconcile statements, periods, accounting changes, corporate actions,
   acquisitions, currency, and diluted shares.
4. Analyze growth, margins, cash conversion, working capital, capex, returns on
   capital, leverage, liquidity, dilution, and capital allocation.
5. Compare a justified peer set and issuer history using compatible definitions.
   Select and execute suitable valuation methods independently.
6. If requested, analyze adjusted price/volume history, trend, momentum,
   volatility, relative strength, levels, and multi-timeframe agreement.
7. Synthesize what changed, thesis/counter-thesis, valuation range, technical
   context, catalysts, risks, invalidation conditions, and monitoring evidence.

## Formulas and decision rules

- Growth = current / prior - 1; CAGR = (ending / beginning)^(1/n) - 1.
- Gross/operating/net margin = matching profit / revenue. ROE = net income /
  average common equity. ROIC = NOPAT / average operating invested capital.
- FCF = operating cash flow - capex under a declared convention. Cash
  conversion = FCF or operating cash flow / net income when meaningful.
- Net debt = debt and debt-like claims - eligible cash. Enterprise value follows
  the complete capital bridge stated in the valuation method.
- P/E, P/B, P/S, EV/revenue, EV/EBITDA, and FCF yield use matched trailing or
  forward denominators and one valuation date. Negative or near-zero
  denominators are not forced into meaningful multiples.
- Technical return, volatility, moving-average, MACD, RSI, Bollinger, ATR, and
  relative-strength calculations use the definitions and parameters in the
  technical companion and one adjusted series.
- Margin of safety = (intrinsic value - dated price) / intrinsic value. A fair-
  value range must come from disclosed DCF, residual-income, DDM, NAV, or
  compatible multiple methodology.
- A composite recommendation or score is optional only when dimensions,
  weights, missing-data rules, horizon, and evidence are visible. Do not average
  correlated signals as independent confirmation.

## Validation and reconciliation

- Confirm balance-sheet and cash-flow identities and reconcile net income to
  operating cash flow.
- Tie segments to consolidated results, EPS to diluted shares, market cap to
  dated price, debt/cash to the valuation bridge, and capital returns to cash
  and equity changes.
- Keep reported and adjusted metrics separate; document normalization,
  acquisition, lease, stock-compensation, and FX treatment.
- Align peer periods, currencies, definitions, business mix, and market dates.
  Recompute peer statistics from the displayed coverage.
- Validate OHLCV integrity, adjustment basis, calendar, indicator warm-up, and
  no-look-ahead behavior; charts must equal tabular values.
- Independently verify valuation sensitivities, scenario probabilities, and
  enterprise-to-equity arithmetic. Missing values remain unavailable.

## Scenario interpretation and limitations

- Build scenarios from explicit operating and valuation drivers: market growth,
  share, price/mix, margin, reinvestment, working capital, capex, dilution,
  financing, discount rate, and terminal assumptions.
- Technical context uses separate lookback and parameter sensitivities; it is
  not mechanically converted into long-run revenue or valuation assumptions.
- Separate cyclical normalization, acquisition effects, and one-time costs from
  structural business change.
- Filings lag, private competitors are opaque, consensus can be stale, technical
  patterns are sample-dependent, and market price embeds expectations.
- A complete report can still be uncertain. Do not manufacture consensus,
  current technical fields, targets, probabilities, or company facts to fill a
  template.

## Evidence-bearing output requirements

- State ticker/listing, as-of date, currencies, periods, peer rule, benchmark,
  accounting/price basis, and coverage.
- Present company and industry context, what changed, financial quality,
  balance sheet and cash flow, capital allocation, peer comparison, selected
  valuation ranges, and technical context when requested.
- Provide thesis and counter-thesis, scenario assumptions, catalysts, ranked
  risks, invalidation conditions, and monitoring observations.
- Every derived value must show formula, source inputs, period, unit/currency,
  and reported-versus-assumed status. Every qualitative claim needs cited
  supporting and disconfirming evidence.
- Follow the report companion for full/comparison deliverables, but omit
  unsupported sections rather than filling them. Close with unavailable inputs
  and an evidence appendix that makes calculations reproducible.
