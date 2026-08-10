# Validation checklist

- `priority` is one of `none | urgent | high | medium | low` and is not used as a substitute for health.

## Grounding

- [ ] Current Goals were read with `goal_portfolio_read`.
- [ ] The factor catalog was read before authoring a definition.
- [ ] An existing Goal was read by id before revision, lifecycle, funding binding, funds transfer, or archive proposals.
- [ ] Material financial recommendations use current ledger observations.

## Definition

- [ ] A newly created Goal starts active; no draft lifecycle is authored or proposed.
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
- [ ] An explicit selected Goal plus one resolved `@account` proceeds directly to an existing-account binding proposal without a duplicate confirmation or balance probe.
- [ ] A funds-transfer proposal is attempted only when the authoritative Goal read shows an active binding.
- [ ] A binding currency matches the current funding plan.
- [ ] Currency changes use release → unbind → definition revision → bind as separate proposals.
- [ ] Bound-account money is real and not duplicated in the source.
- [ ] Contribution/release account, balance, currency, settlement, fee, and provenance are valid.
- [ ] A bound Goal uses the atomic archive proposal, never a lifecycle archive transition.

## Proposal

- [ ] The terminal tool matches exactly one state machine.
- [ ] The proposal includes a generation-time observation snapshot when factors are defined.
- [ ] Final text uses the proposal token once and does not claim execution.
