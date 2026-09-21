# Options strategy payoff reference

Represent every strategy as explicit legs. Do not rely on a strategy label to
supply strikes, premiums, quantities, multipliers, or expiries.

## General expiry equation

For one option leg, let `side = 1` for long and `side = -1` for short:

```text
call_intrinsic(S, K) = max(S - K, 0)
put_intrinsic(S, K) = max(K - S, 0)

leg_expiry_pnl =
    side * quantity * multiplier * (intrinsic - premium_per_unit)

strategy_expiry_pnl = sum(leg_expiry_pnl) + stock_or_cash_leg_pnl
```

Premiums are positive quoted amounts in this equation; the side controls whether
the premium is paid or received. Keep currency and per-unit versus per-contract
identity explicit.

Use `analysis_exec` to evaluate the equation over a sufficiently wide spot
grid, locate break-even roots, and determine bounded or unbounded outcomes.
Publish answerable results with `$VESTRY_RESULTS_PATH` and include expiry, leg set,
currency, precision, rounding, and scenario scope.

## Common structures

### Vertical spread

Two options of the same type and expiry with different strikes. A debit spread
is long the near strike and short the farther strike in the directional sense;
a credit spread reverses the sides. Validate strike order rather than silently
sorting user input.

### Butterfly

Three strikes with quantities `+1, -2, +1` for a long symmetric butterfly.
A broken-wing butterfly uses unequal strike widths and may retain directional
tail exposure; compute it from the actual legs.

### Iron condor

A short put spread and short call spread sharing an expiry, normally with:

```text
put_long_strike < put_short_strike < call_short_strike < call_long_strike
```

Compute maximum loss separately for each wing when widths differ.

### Straddle and strangle

A long straddle combines a call and put at the same strike and expiry. A long
strangle uses a lower put strike and higher call strike. Reverse sides for short
structures and preserve their potentially large or unbounded tail loss.

### Covered call

Combine a long stock leg with a short call. Stock quantity must match the option
multiplier and contract count before it can be described as fully covered.

### Protective put and collar

A protective put combines long stock with a long put. A collar also adds a short
call. Report the protected floor, capped upside when present, and net premium
from the actual legs.

### Cash-secured or naked short put

Both have the same option payoff; their funding and risk context differ. Describe
a put as cash-secured only when the required cash collateral is explicitly part
of the inputs.

### Calendar spread

Near- and far-expiry options share a strike but not expiry. There is no single
joint expiry payoff curve while both legs retain time value. Value each leg at
the same valuation time with its own time to expiry and volatility input, and
show a named near-expiry scenario rather than claiming a fixed maximum profit.

## Pre-expiry model value

Use the theoretical model in `bs_code.md` only when its assumptions fit. Each
leg may require its own volatility, dividend, and expiry. Aggregate model values
after per-leg calculation and keep them separate from expiry payoff.

At or after expiry, use intrinsic value. A zero-volatility or invalid-time input
requires an explicit limiting treatment or an unavailable model result; do not
hide invalid inputs by clipping the final strategy value.

## Structured input contract

Pass only current-turn `{name, selection, evidence_ref}` inputs. Choose
`value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Run them through
`analysis_exec` and
read them with `$VESTRY_DATA_DIR`. Validate:

- call or put type and long or short side;
- positive quantity and multiplier;
- positive strikes and non-negative premiums;
- expiry and valuation timestamps;
- common currency or an explicit conversion;
- stock coverage or collateral claims; and
- model-specific assumptions.

The runtime binds the complete inherited data manifest and execution receipt. A payoff chart is a
registered artifact derived from the same emitted leg and strategy values, not a
separate calculation path.
