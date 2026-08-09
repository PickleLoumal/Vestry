# Validation checklist

## Grounding

- [ ] Current Goals were read with `goal_portfolio_read`.
- [ ] The factor catalog was read before authoring a definition.
- [ ] An existing Goal was read by id before revision or lifecycle transition.
- [ ] Material financial recommendations use current ledger observations.

## Definition

- [ ] The proposal is a complete immutable revision, not a field patch.
- [ ] Every metric key, direction, and window is catalog-valid.
- [ ] Exactly one factor is presentation-primary when factors exist.
- [ ] Healthy and critical boundaries form the correct at-risk band.
- [ ] Presentation role and health effect are treated independently.
- [ ] Disabled factor rules remain revisioned but do not affect health or weakest-factor selection.
- [ ] Every threshold, target, transfer, settlement, rate, and fee quantity is a canonical decimal string.
- [ ] No arbitrary definition metadata extension bag is authored.
- [ ] No `status`, `current_status`, `health_score`, `on_track`, `blocked`, or `completed` field appears.

## Funding

- [ ] Funding is optional and does not imply a Goal kind.
- [ ] Funding-plan currency and target are definition intent; account binding is a separate command.
- [ ] A binding currency matches the current funding plan.
- [ ] Currency changes use release → unbind → definition revision → bind as separate proposals.
- [ ] Bound-account money is real and not duplicated in the source.
- [ ] Contribution/release account, balance, currency, settlement, fee, and provenance are valid.
- [ ] A bound Goal uses the atomic archive proposal, never a lifecycle archive transition.

## Proposal

- [ ] The terminal tool matches exactly one state machine.
- [ ] The proposal includes a generation-time observation snapshot when factors are defined.
- [ ] Final text uses the proposal token once and does not claim execution.
