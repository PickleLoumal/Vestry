# Black-Scholes model reference

The formulas are language-neutral. Vestry evaluates them with complete Python
source inside structured `analysis_exec`; there is no JavaScript-only
restriction.

## Assumptions and inputs

The standard European model assumes continuous trading, lognormal underlying
returns, constant volatility and rates, no arbitrage, and no early exercise.
Required inputs are:

- `S`: underlying price;
- `K`: strike;
- `T`: years to expiry;
- `sigma`: annualized volatility as a ratio;
- `r`: continuously compounded risk-free rate as a ratio; and
- `q`: continuous dividend yield as a ratio.

Require `S > 0`, `K > 0`, `T > 0`, and `sigma > 0`. Convert dates to a
declared day-count convention and keep percentage-versus-ratio units explicit.

## Price

```text
d1 = [ln(S/K) + (r - q + 0.5*sigma^2)*T] / (sigma*sqrt(T))
d2 = d1 - sigma*sqrt(T)

call = S*exp(-q*T)*N(d1) - K*exp(-r*T)*N(d2)
put  = K*exp(-r*T)*N(-d2) - S*exp(-q*T)*N(-d1)
```

`N` is the standard-normal cumulative distribution. The model value is per
underlying unit; multiply by contract multiplier and quantity only at the
position layer.

## Core Greeks

```text
call_delta = exp(-q*T)*N(d1)
put_delta = exp(-q*T)*(N(d1) - 1)
gamma = exp(-q*T)*normal_pdf(d1) / (S*sigma*sqrt(T))
vega = S*exp(-q*T)*normal_pdf(d1)*sqrt(T)
```

State whether vega is reported per unit volatility or per one percentage point.
Theta and rho likewise need explicit time and rate scaling.

## Structured execution

Use `analysis_exec` and the native VQL input/reference contract for prices and
Greeks. Preserve currency, per-contract or per-unit identity, precision,
rounding, valuation time, expiry and leg scope in each result.

For American exercise, discrete dividends, barriers, or other path-dependent
features, do not label the European closed form exact. Use an appropriate
explicit scenario model or limit the output to expiry payoff.
