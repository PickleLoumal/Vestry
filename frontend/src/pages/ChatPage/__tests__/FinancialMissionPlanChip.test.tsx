import type { FinancialMission, FinancialMissionNode } from '@/features/missions'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { FinancialMissionPlanChip, buildFinancialMissionPlan } from '../FinancialMissionPlanChip'

const INPUT_FINGERPRINT = 'sha256:1111111111111111111111111111111111111111111111111111111111111111'

function missionNode(
  id: string,
  title: string,
  position: number,
  overrides: Partial<FinancialMissionNode>
): FinancialMissionNode {
  return {
    id,
    mission_id: 'mission-1',
    user_id: 'user-1',
    node_key: id,
    kind: 'compute',
    executor: 'vestry_loop',
    title,
    instruction: title,
    spec: {},
    position,
    status: 'pending',
    effective_state: 'pending',
    input_fingerprint: INPUT_FINGERPRINT,
    executed_input_fingerprint: null,
    executed_ledger_revision: null,
    output_fingerprint: null,
    last_error: null,
    created_at: '2026-08-28T00:00:00Z',
    updated_at: '2026-08-28T00:00:00Z',
    ...overrides,
  }
}

function missionFixture(): FinancialMission {
  return {
    id: 'mission-1',
    user_id: 'user-1',
    ledger_id: 'ledger-1',
    origin_session_id: 'session-1',
    objective: 'Decide whether to repay the mortgage early',
    status: 'active',
    version: 4,
    acceptance_clauses: [],
    outcome_evaluation_plan: {
      schema_version: 1,
      method: 'all_clauses',
      clause_ids: [],
    },
    active_ledger_revision: 1,
    token_budget: null,
    tokens_used: 0,
    deadline_at: null,
    created_at: '2026-08-28T00:00:00Z',
    updated_at: '2026-08-28T00:00:00Z',
    completed_at: null,
    nodes: [
      missionNode('capture', 'Capture current financial position', 0, {
        status: 'succeeded',
        effective_state: 'succeeded',
        executed_input_fingerprint: INPUT_FINGERPRINT,
        executed_ledger_revision: 1,
      }),
      // Ran against an older Ledger revision: still executed, inputs moved on.
      missionNode('stale', 'Refresh changed mortgage assumptions', 1, {
        status: 'succeeded',
        effective_state: 'stale',
        executed_input_fingerprint: INPUT_FINGERPRINT,
        executed_ledger_revision: 0,
      }),
      missionNode('compare', 'Compare repayment scenarios', 2, {
        status: 'running',
        effective_state: 'running',
      }),
      missionNode('publish', 'Publish recommendation', 3, {
        effective_state: 'ready',
      }),
    ],
    edges: [],
    resources: [],
  }
}

describe('FinancialMissionPlanChip', () => {
  it('does not count historical cancelled nodes after a plan replacement', () => {
    const mission = missionFixture()
    mission.nodes[3] = { ...mission.nodes[3], status: 'cancelled', effective_state: 'cancelled' }
    const plan = buildFinancialMissionPlan(mission)
    expect(plan.map((item) => item.key)).toEqual(['capture', 'stale', 'compare'])
    render(<FinancialMissionPlanChip mission={mission} />)
    expect(screen.getByRole('button', { name: 'Step 3 / 3' })).toBeInTheDocument()
  })

  it('uses the Agent thinking light-pill shell with Codex step projection', async () => {
    const { container } = render(<FinancialMissionPlanChip mission={missionFixture()} />)

    const chip = container.querySelector('[data-financial-mission-plan-chip]')
    expect(chip).toBeInTheDocument()

    const trigger = screen.getByRole('button', { name: 'Step 3 / 4' })
    expect(trigger).toHaveClass('thinking-orbs-light-pill', 'h-8', 'rounded-full')
    expect(container.querySelector('[data-financial-mission-progress="50"]')).toBeInTheDocument()

    fireEvent.click(trigger)
    const tooltip = await screen.findByRole('tooltip')
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    expect(chip).toContainElement(tooltip)
    expect(
      within(tooltip).getAllByText(
        /Capture current financial position|Refresh changed mortgage assumptions|Compare repayment scenarios|Publish recommendation/
      )
    ).toHaveLength(4)
    expect(
      Array.from(tooltip.querySelectorAll('[data-financial-mission-step-status]')).map((row) =>
        row.getAttribute('data-financial-mission-step-status')
      )
    ).toEqual(['completed', 'completed', 'in_progress', 'pending'])
  })

  it('keeps the checkmark on a stale step so the ring tracks the step counter', () => {
    const mission = missionFixture()
    const { container } = render(<FinancialMissionPlanChip mission={mission} />)

    // A Ledger write retires a step's inputs without unmaking the run, so the
    // ring must not fall behind the "Step 3 / 4" counter next to it.
    expect(screen.getByRole('button', { name: 'Step 3 / 4' })).toBeInTheDocument()
    expect(container.querySelector('[data-financial-mission-progress="50"]')).toBeInTheDocument()
    expect(buildFinancialMissionPlan(mission).map((item) => item.status)).toEqual([
      'completed',
      'completed',
      'in_progress',
      'pending',
    ])
  })
})
