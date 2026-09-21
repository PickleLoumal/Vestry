# ISO 14971 medical-device risk method

## Scope and required inputs

Establish the device, intended use, reasonably foreseeable misuse, users, use
environment, lifecycle stages, risk acceptability policy, severity/probability
scales, and available design, verification, clinical, production, and post-market
evidence. Preserve the organization's approved scales and criteria; a generic RPN
threshold must not replace them.

## Canonical domain definitions

- A hazard is a potential source of harm; a sequence of events can create a
  hazardous situation in which people, property, or environment are exposed; harm
  is the resulting injury or damage. A failure mode is not automatically a hazard.
- Initial risk precedes controls; residual risk follows verified and effective
  controls. Individual residual risk and overall residual risk are distinct reviews.
- Probability of occurrence of harm and severity follow the organization's approved
  definitions. Detectability/RPN may support prioritization but does not silently
  replace the approved risk acceptability policy.
- Planned control, implemented control, verified implementation, and demonstrated
  effectiveness are separate evidence states.

## Ordered analysis workflow

For each item, record:

`hazard -> foreseeable sequence of events -> hazardous situation -> harm`

Keep hazards distinct from failures and harms. Include normal operation and fault
conditions across transport, storage, installation, use, maintenance, cybersecurity,
decommissioning, and disposal where applicable. Select methods by question:

- preliminary hazard analysis for broad lifecycle coverage;
- design/process/use FMEA for failure-mode detail;
- fault-tree analysis for top-event causal combinations;
- HAZOP or structured guidewords for deviations;
- use-related analysis for task, perception, cognition, and interaction failures;
- software and cybersecurity analysis for failure and threat paths that can cause harm.

Then estimate initial risk, select controls in the required hierarchy, trace each
control to design output and verification/effectiveness evidence, reassess residual
risk and introduced hazards, evaluate individual and overall residual risk, and
define lifecycle monitoring/review triggers.

## Formulas and decision rules

Apply the approved probability and severity scales to initial risk. If the policy
uses detectability or RPN, show its arithmetic but retain probability-of-harm and
severity as the decision basis required by the risk process.

```text
initial_risk = approved_risk_function(probability_of_harm, severity)
RPN = severity * occurrence * detectability  # only when the approved process uses it
residual_risk = approved_risk_function(residual_probability, residual_severity)
```

Select controls in this order: inherent safety by design, protective measures in
the device/manufacturing process, then information for safety or training. For each
control, identify owner, design output, implementation evidence, verification of
implementation, and evidence of effectiveness. Re-estimate residual risk after the
control and check whether the control introduces new hazards or changes other risks.

When residual risk is not acceptable, document the benefit-risk question, evidence,
uncertainty, and additional controls; do not turn a numerical score into an automatic
benefit-risk conclusion. Evaluate overall residual risk across the device, not only
individual rows.

## Validation and reconciliation

- Every identified hazard and hazardous situation must trace to harms, controls,
  verification/effectiveness evidence, residual assessment, and disposition.
- Missing evidence remains explicit; planned verification is not completed evidence.
- Reconcile the risk file with design changes, complaints, vigilance, CAPA, production
  trends, literature, and post-market signals through defined review triggers.
- Confirm each score uses the approved scale, each control has implementation and
  effectiveness evidence, and new/changed risks feed back into the same trace.

## Scenario interpretation and limitations

Assess normal use, reasonably foreseeable misuse, single faults, combinations,
use errors, software/cybersecurity paths, production variation, and post-market
signals only to the extent supported by the device context. Missing clinical,
verification, complaint, or standards evidence stays unavailable. Benefit-risk
reasoning states alternatives, benefits, residual harms, affected populations,
uncertainty, and additional controls; a matrix cell alone cannot decide it.

## Evidence-bearing output requirements

The output includes device/scope assumptions, risk-acceptability criteria, method,
risk chain table, initial and residual calculations, controls and owners, verification
and effectiveness evidence, benefit-risk records, unresolved evidence, individual
and overall residual-risk conclusions, and lifecycle monitoring actions. Every row
traces source evidence, version/date, calculation, control, and disposition.

For detailed artifact structures, load the existing companions under `references/`,
especially `risk-management-framework.md`, `risk-analysis-techniques.md`,
`risk-evaluation.md`, `risk-control.md`, `benefit-risk-analysis.md`,
`risk-management-report.md`, and `risk-management-tools.md`.
