# Earnings call analysis domain method

## Scope and required inputs

- Resolve company, ticker, fiscal period, call date and timezone, publication
  time, participants, source completeness, and the user's focus.
- Require the call transcript or recording-derived text, prepared remarks, Q&A,
  earnings release, filed financial statements, presentation, and prior
  comparable guidance when the requested conclusion depends on them.
- Prior-call comparison requires the prior transcript and its contemporaneous
  release. Beat/miss or revision analysis requires a cited expectation snapshot
  dated before the result.
- Record whether the source is full, excerpted, corrected, translated, or
  third-party. Missing sections constrain tone and Q&A conclusions.

## Canonical domain definitions

- Prepared remarks and Q&A are distinct corpora. Questions, executive answers,
  operator text, and analyst commentary retain speaker identity.
- Guidance is management's forward range or point estimate for a defined metric
  and period. Outlook language without a measurable definition is qualitative.
- A beat or miss compares actual and expectation on the same metric,
  accounting basis, currency, share basis, and timestamp.
- Tone is an evidence-backed interpretation of specificity, confidence,
  transparency, and responsiveness; it is not a sentiment score inferred from
  isolated words.
- A theme is a repeated or strategically material topic. Frequency alone does
  not establish importance.
- Changed language means a material semantic difference from a comparable prior
  statement, not merely different wording.

## Ordered analysis workflow

1. Verify event identity, source completeness, fiscal period, speaker labels,
   and chronology across transcript, release, filing, and presentation.
2. Reconcile reported results and definitions before interpreting management's
   explanation or calculating a beat/miss.
3. Separate prepared remarks from Q&A; extract operating drivers, guidance,
   capital allocation, strategy, risks, and explicit commitments with speaker
   and location.
4. Assess tone through specificity, quantified commitments, acknowledgement of
   problems, answer directness, and consistency with disclosed results.
5. Compare guidance and language with the previous comparable call and prior
   commitments; identify raised, maintained, lowered, withdrawn, narrowed, or
   widened ranges.
6. Analyze analyst concerns, repeated follow-ups, evasions, contradictions, and
   genuinely new information in Q&A.
7. Map findings to the investment thesis, model assumptions, catalysts, risks,
   and observable monitoring items without inventing consensus or targets.

## Formulas and decision rules

- Guidance midpoint = (lower bound + upper bound) / 2 when the range is linear
  and both bounds share a definition.
- Guidance range width = upper - lower; normalized width = width / absolute
  midpoint when the midpoint is meaningful.
- Beat/miss amount = actual - expectation. Beat/miss percent = amount /
  absolute expectation, except where zero or sign changes make percentages
  misleading.
- Guidance revision = current comparable midpoint - prior midpoint; percentage
  revision uses the absolute prior midpoint as denominator when meaningful.
- Margin change in basis points = (current margin - prior margin) × 10,000 when
  margins are represented as decimals.
- Theme counts may support navigation but never determine rank without
  strategic materiality and context.
- A tone judgment requires multiple attributable observations or a material
  contradiction. Do not infer confidence from a single hedge word.
- Quote only enough text to substantiate the interpretation and preserve
  speaker, section, and context.

## Validation and reconciliation

- Confirm all documents describe the same company, event, fiscal period, and
  accounting basis; detect preliminary versus final or corrected versions.
- Reconcile revenue, EPS, margins, cash flow, segment figures, and guidance
  definitions to the earnings release or filing. Separate GAAP and adjusted
  measures.
- Check quote attribution, transcript order, duplicate speaker turns,
  translation uncertainty, and omitted audio or Q&A segments.
- Match expectation snapshots to timestamps before the release and identify
  source coverage; an after-the-fact estimate is not a valid baseline.
- Recalculate guidance midpoints, revisions, growth, and margin bridges; verify
  tables tie to quoted source values.
- A prior-call comparison is invalid if periods, seasonal basis, or metric
  definitions changed without a bridge.

## Scenario interpretation and limitations

- Treat management language as interested communication, not neutral evidence.
  Cross-check claims against reported figures and delivery on prior commitments.
- Transcript tone can be distorted by transcription, translation, prepared
  scripts, speaker style, and legal phrasing. Do not diagnose intent.
- Price reactions are confounded by expectations, macro moves, positioning, and
  events outside the call. Temporal alignment does not prove the call caused
  the move.
- Thesis scenarios should vary explicit operating or guidance assumptions; do
  not translate a qualitative tone label directly into a valuation change.
- Incomplete transcripts, unavailable consensus, or absent prior calls require
  narrower conclusions rather than model-generated substitutes.

## Evidence-bearing output requirements

- Begin with call metadata, source completeness, fiscal period, and expectation
  snapshot time.
- Provide an executive readout, ranked themes, tone assessment, guidance table,
  Q&A findings, prior-call changes, thesis implications, catalysts, risks, and
  monitoring items.
- Every qualitative conclusion must cite attributable text or a reconciled
  numeric observation. Every derived quantity must show metric definition,
  formula, period, currency/unit, and source inputs.
- Separate facts, management claims, expectation comparisons, user assumptions,
  and analyst interpretation. Label unavailable evidence explicitly.
- Include a compact evidence appendix mapping each material claim to speaker or
  document, section, date, and reported-versus-derived status; do not output a
  recommendation or price target unsupported by a separate valuation method.
