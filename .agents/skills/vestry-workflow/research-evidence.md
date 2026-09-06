# Production research evidence

For evidence, attribution, prompting, model-tool authoring, or verification
research, a paper that supports a broad principle does not automatically
support a locally invented production protocol. Keep three evidence tiers
explicit:

1. **Direct evidence**: the paper or official specification evaluates the same
   mechanism under materially comparable constraints.
2. **Transfer argument**: the source supports a related mechanism, and the
   differences, assumptions, and threats to validity are written down.
3. **Design hypothesis**: a new schema, prompt, classifier, retry loop, or
   compiler behavior inferred by the team. This is not “paper-backed” until
   Vestry-specific experiments support it.

Attribute-first and planning research may justify studying evidence selection
before generation; it does not by itself validate a new terminal tool or claim
schema. Citation and factuality research may justify separate metrics; it does
not prove that a hard publication gate improves a real Vestry answer. Record
this distinction using the source, the exact adopted claim, the unsupported
extrapolation, and the falsification test.

Before introducing an unproven protocol on the production answer path, establish:

1. Freeze and capture a complete real-runtime baseline.
2. Pre-register one falsifiable intervention, including liveness, task
   completeness, answer quality, latency, retries, and rollback conditions.
3. Run it offline or shadow-only with the real sidecar account and target model.
4. Reject it immediately if any complete answer disappears, is retracted,
   exceeds the frozen retry budget, or loses requested entities/sections—even
   when evidence coverage appears higher.
5. Repeat against frozen complex and held-out scenarios before touching the
   production hot path.
6. Only then make the smallest production change and preserve an immediate,
   explicit rollback.

Hard rules:

- **Liveness precedes coverage.** Final-answer delivery must be 100%. A run with
  no stable answer is a failed run and cannot have a successful coverage score.
- **Task completeness precedes denominator optimization.** Never improve
  coverage by deleting requested people, periods, categories, records, or
  interpretations.
- **No research-by-production.** Unproven schemas, role taxonomies, retry
  policies, or prompt protocols may not be tested first on the user-visible hot
  path.
- **No broad-paper laundering.** Do not describe an original implementation as
  academically supported when the source only motivates the research question.
- **No revision coercion.** A validator may return one local actionable defect;
  repeated whole-answer resubmission is a liveness failure and triggers rollback.
- **Preserve delivery without fabricating confidence.** Claim-local authoring
  defects remain explicit. Publication and integrity handling follow current
  session instructions and the named repository attribution contract; a broad
  research principle cannot override that contract.
