# Position-size scenario reference

Position sizing is an illustration based on explicit user constraints. It must
not infer account value, risk tolerance, liquidity, or stop policy.

## Required inputs

Require current-turn evidence for:

- account or scenario capital;
- maximum loss amount or loss ratio selected by the user;
- entry and stop scenarios;
- security price and currency;
- contract multiplier when applicable;
- maximum position or concentration constraint; and
- relevant liquidity or lot-size constraint when requested.

Do not supply a default risk percentage, stop distance, profit target, or
portfolio cap as if it were suitable for the user.

## Core calculations

```text
risk_budget = scenario_capital * selected_risk_ratio
risk_per_unit = abs(entry_price - stop_price) * multiplier
units_by_risk = floor(risk_budget / risk_per_unit)
units_by_cap = floor(max_position_value / (entry_price * multiplier))
scenario_units = min(units_by_risk, units_by_cap, liquidity_or_lot_limit)
scenario_loss = scenario_units * risk_per_unit
scenario_notional = scenario_units * entry_price * multiplier
```

Reject a zero risk distance and preserve currency identity. Slippage, gaps,
taxes, fees, and inability to execute at the stop mean realized loss can exceed
the illustration.

## Structured execution

Use `analysis_exec` under its tool contract to publish the risk budget, per-unit risk, limiting constraint, units, notional, and scenario loss. Preserve currency and scenario scope.

Alternative stops, pyramiding tranches, or exit levels are separate user-defined
scenarios. Do not present historical win rates or stylized examples as evidence
that a sizing rule will be profitable.
