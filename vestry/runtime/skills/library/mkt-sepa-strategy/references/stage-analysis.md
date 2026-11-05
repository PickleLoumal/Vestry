# Price-cycle stage analysis

Stage analysis is a descriptive trend framework. It does not identify a certain
future path or authorize a trade.

## Four stages

- **Stage 1 — basing:** price oscillates around a flat or stabilizing long-term
  moving average after a prior decline.
- **Stage 2 — advancing:** price is above a rising long-term average and
  intermediate averages are positively aligned.
- **Stage 3 — topping:** price becomes volatile around a flattening long-term
  average after an advance; distribution is a hypothesis unless volume evidence
  supports it.
- **Stage 4 — declining:** price is below a falling long-term average and rally
  attempts fail to restore the prior alignment.

Transitions are gradual. A single crossover is not enough to establish a stage.

## Structured assessment

Use one sufficiently long `market_quote_history` window. In `analysis_exec`,
calculate the named moving averages, slopes over explicit comparison windows,
price distance from each average, swing structure, and volume characteristics
when volume evidence exists.

Retain the captured series references and calculation windows in the published
VQL diagnostics.
The stage label must list the criteria that support it and any unavailable
criteria. If evidence fits more than one stage, report a transition or
indeterminate state rather than forcing a label.

Base counts and breakout labels are framework annotations. They require a
declared segmentation method and must not be treated as probabilities.
