# Output contract

## Review output

Lead with findings ordered by severity. Use this shape for each finding:

```text
[Critical|High|Medium|Low] Finding title
Evidence: exact file/function/payload fields
Violated rule: domain invariant or consumer contract
Impact: wrong amount, duplicate advice, missed obligation, or misleading wording
Recommendation: owning layer and coherent correction
Regression seam: test that reproduces the user-visible state
```

Then provide:

```text
Verdict: sound | conditionally sound | unsound

State matrix:
- affected statement rows and every independent state axis

Methodology assessment:
- what was correctly traced
- what was assumed without evidence
- whether the proposed layer owns the rule

Required decision:
- product-semantic choice that cannot safely be inferred, if any
```

Do not bury a critical semantic error under a general summary. Do not implement during a review-only task.

## Implementation handoff

When the user explicitly requests implementation, finish with:

```text
Changed:
- Domain policy:
- Persistence/API contract:
- Tool/fact contract:
- Frontend wording:
- Tests:

Verified:
- targeted commands and results

Not verified:
- blocked or intentionally skipped surfaces

Residual risks:
- semantic choices or migration concerns
```

State why the chosen regression seam matches the original failure. Call out unrelated dirty files without modifying them.
