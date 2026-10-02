# Options payoff analysis

Calculate expiry payoff and, when the required assumptions exist, pre-expiry
theoretical value and sensitivities for an explicit multi-leg position.

## Input contract

Every leg needs option type, long or short side, quantity, contract multiplier,
strike, premium, expiry, and currency. Pre-expiry modeling also requires
valuation time, underlying price, volatility, risk-free rate, dividend yield,
and exercise style. Ask for missing position inputs instead of guessing.

Use `market_quote_history` for the underlying price. Use `web_search` only for
dated public contract specifications or macro observations. User-supplied
premiums and position details remain current-turn user evidence.

## Structured analysis

Use `analysis_exec` for:

- per-leg and aggregate expiry payoff;
- break-even points and bounded or unbounded maximum outcomes;
- covered calls, protective puts, verticals, straddles, strangles, butterflies,
  iron condors, collars, and arbitrary explicit leg sets;
- Black-Scholes-compatible values and Greeks where assumptions fit; and
- scenario grids or a registered payoff artifact.

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

- `references/strategies.md` defines expiry-payoff structures.
- `references/bs_code.md` defines the language-neutral theoretical model.

Keep expiry payoff separate from pre-expiry model value. A model sensitivity is
not an executable quote or a recommendation to trade.
