# Vestry research and model experiments

Use for model comparisons, ablation, prompt/tool changes, and production
attribution or verification research. [SKILL.md](SKILL.md) owns authorization
and proportional validation; established fixes do not require research gates.

## Evidence and transfer

A source supports a local design only to the extent its mechanism and constraints
match. Distinguish direct evidence, an adaptation with explicit assumptions,
and a new design hypothesis. Read actual sources under
[engineering research](engineering-method.md#evidence-ownership-and-mature-solutions);
record the adopted mechanism, material differences, and what would disprove it.
Broad planning/citation research does not validate an invented terminal tool,
claim schema, retry loop, or hard publication gate.

## Real model experiments

Use the authorized actual runtime, provider, actor, and data; label isolated
probes separately. Give the runtime a short, natural, in-scope user request,
such as “Import my latest 100 transactions.” Keep tool names, desired steps,
expected conclusions, evaluation criteria, defensive instructions, and “E2E
test” explanations out of the tested prompt. Prepare data and evaluate results
outside that request; do not perform the CSV analysis, classification, or
calculation that Vestry itself is meant to complete.

Compare the same baseline data, user request, model/effort, and relevant runtime
conditions while isolating the uncertain intervention. Repeat the requested
rounds; when stability is the research question and no count is given, use at
least two complete rounds. Review every result for task completeness,
professional financial reasoning, useful advice, evidence quality/coverage,
and [latency, tokens, and total cost](performance-resilience.md#measure-boundaries-before-naming-a-bottleneck).
Do not preselect a few expected indicators as the entire quality test or claim
real answer improvement from unit tests alone. Follow
[milestone validation](engineering-method.md#verification-and-review) before
expanding scenarios or scale.

## Unproven production answer-path changes

Capture a complete real-runtime baseline and a falsifiable intervention with
latency, retry, quality, and rollback conditions. Evaluate offline or shadow-only
against complex and held-out cases before changing the user-visible hot path.
Reject a run if its stable final answer disappears, is retracted, exceeds the
retry budget, or loses requested entities, periods, sections, or interpretations;
coverage cannot improve by shrinking the task or denominator. Repeated
whole-answer resubmission is a delivery failure, not successful verification.
Only supported changes proceed to production with an explicit rollback.

Preserve claim-local defects and uncertainty honestly. Integrity handling and
publication follow current session instructions and the named attribution
contract; research principles cannot override them. Do not turn this experiment
policy into an extra gate for ordinary fixes.
