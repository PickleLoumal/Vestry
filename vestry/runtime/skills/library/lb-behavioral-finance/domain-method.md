# Behavioral finance domain method

## Scope and required inputs

- Define security or market, population of interest, hypothesized bias, event or
  formation date, observation and holding windows, benchmark or factor model,
  as-of date, and decision question.
- Require adjusted price/volume history and timestamped event evidence.
  Cross-sectional claims require a documented universe; investor-behavior claims
  require actual holdings, transactions, surveys, or flow evidence.
- Earnings surprise, analyst behavior, capital flow, turnover, short interest,
  or sentiment inputs must be separately sourced and synchronized.
- Predefine thresholds, ranking rules, exclusions, and alternative explanations.
  Price alone cannot identify individual beliefs or motives.

## Canonical domain definitions

- Overreaction is a price response that subsequently reverses beyond what the
  information and risk exposure would imply; a large decline alone is not proof.
- Underreaction is delayed incorporation of information, often tested as
  post-event drift after controlling for market and risk factors.
- Disposition effect concerns asymmetric realization of gains and losses and
  requires transaction or holding evidence; chart resistance is not direct proof.
- Anchoring is excess influence of a salient reference value. A breakout near a
  prior high is only a market pattern unless behavior is independently observed.
- Herding is correlated action beyond common information or fundamentals.
  Correlated returns or volume can instead reflect shared exposures.
- Overconfidence concerns miscalibrated beliefs or excessive trading relative
  to information; high turnover alone is an imperfect proxy.

## Ordered analysis workflow

1. State a falsifiable behavioral hypothesis, expected sign, formation window,
   evaluation window, benchmark, and observations that would reject it.
2. Validate event timing and freeze the information available at the event; align
   price, benchmark, volume, and supporting behavioral evidence.
3. Calculate raw and abnormal returns, volume/turnover anomalies, formation
   ranks, reversal or drift paths, and cross-sectional comparisons as applicable.
4. Test alternative explanations such as fundamental news, risk-factor exposure,
   liquidity, short constraints, tax effects, index changes, and macro shocks.
5. Compare subperiods, peers, and event types; examine persistence after costs
   and sensitivity to window and benchmark.
6. Classify the result as supported, mixed, unsupported, or untestable with the
   available evidence.
7. Translate any supported pattern into conditional monitoring or scenario
   implications, not a diagnosis or guaranteed trade.

## Formulas and decision rules

- Raw return = P_t / P_(t-1) - 1 on one adjusted-return basis.
- Market-adjusted abnormal return AR_t = R_i,t - R_m,t. A factor-model abnormal
  return uses coefficients estimated only from a pre-event window.
- Cumulative abnormal return CAR[a,b] = sum of AR_t over the event window.
- Buy-and-hold abnormal return = product(1 + R_i,t) - product(1 + R_b,t) over
  matched dates.
- Momentum or reversal spread = return of the predeclared winner/loser portfolio
  minus its comparator under common weights and rebalancing.
- Turnover anomaly or volume ratio compares current activity with a declared
  historical distribution; use robust standardization when outliers are common.
- Anchoring distance = current price / reference price - 1; the reference must
  be selected before observing the outcome.
- Signal strength requires economic magnitude, persistence, breadth, and
  robustness after costs—not a fixed universal cutoff.
- Correct for multiple hypotheses and avoid choosing event windows after seeing
  the price path.

## Validation and reconciliation

- Verify event publication time against exchange timezone and session; prevent
  post-event information from entering the formation window.
- Reconcile corporate actions, delistings, suspended trading, missing bars,
  benchmark membership, and currency.
- Use a survivorship-free universe and preserve names with missing or poor
  outcomes when making cross-sectional claims.
- Match benchmark and factor exposures, inspect pre-event trends, and separate
  overlapping events.
- Recalculate ranks, abnormal returns, CAR, and charts; show sample size,
  dispersion, and sensitivity rather than only averages.
- Behavioral labels require evidence beyond price where the construct concerns
  actual investor actions. Otherwise label the result a compatible market
  pattern, not a demonstrated bias.

## Scenario interpretation and limitations

- Behavioral patterns are probabilistic and can reverse with valuation, regime,
  liquidity, policy, or information quality. Momentum and reversal can coexist
  at different horizons.
- Event samples are often selected, small, and nonindependent. Data mining,
  publication bias, look-ahead, survivorship, and transaction costs can erase an
  apparent effect.
- Common information, risk premia, forced flows, microstructure, and market
  design are alternative explanations to bias.
- Aggregate market evidence cannot diagnose a named person's psychology.
  Ethical language should describe observable behavior and uncertainty.
- Historical persistence is not a probability of a future move without a
  validated, out-of-sample model.

## Evidence-bearing output requirements

- State hypothesis, construct definition, security/universe, event, windows,
  benchmark/factor model, as-of date, and available behavioral evidence.
- Present event chronology, raw and abnormal returns, activity measures,
  sample/peer comparisons, persistence, costs, and sensitivity.
- Separate observed data, behavioral proxy, alternative explanations, derived
  results, and interpretation.
- Classify support strength and identify what evidence would disconfirm the
  hypothesis or upgrade a compatible pattern to direct behavioral evidence.
- End with conditional implications, failure conditions, unavailable inputs,
  and a source appendix. Do not infer individual psychology or issue an
  unsupported trading instruction.
