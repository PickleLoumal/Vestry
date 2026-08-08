import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('@/components/goals/GoalFundingArchiveDialog', () => ({
  GoalFundingArchiveDialog: () => <div>Archive funded Goal</div>,
}))

import { GoalFundingActions } from './GoalFundingActions'

const goal = {
  id: 'goal-trip',
  lifecycle_state: 'active',
  definition: { title: 'Japan trip' },
  funding: {
    binding_revision: 1,
    funding_mode: 'virtual' as const,
    funding_account: {
      id: 'goal-account',
      name: 'Japan trip account',
      currency_code: 'HKD',
      is_virtual: true,
      current_balance: '12500',
    },
    current_amount: '12500',
    status: 'below_target' as const,
    source_breakdown: [],
    availability: 'available' as const,
    as_of: '2026-08-07',
    captured_at: '2026-08-07T23:59:59Z',
    source_record_key: 'goal-trip:funding:1',
    source_revision: 'ledger@1',
    scope_payload: {
      scope_kind: 'goal_funding_progress' as const,
      ledger_id: 'ledger-1',
      goal_id: 'goal-trip',
      definition_revision_id: 'definition-1',
      binding_revision: 1,
      funding_account_id: 'goal-account',
      currency: 'HKD',
      as_of: '2026-08-07',
      evaluator_version: 'goal-funding-v1',
    },
    scope_fingerprint: 'a'.repeat(64),
    evaluator_version: 'goal-funding-v1',
  },
}

describe('GoalFundingActions', () => {
  it('offers explicit contribution, release, and atomic archive operations', () => {
    render(<GoalFundingActions goal={goal} />)

    expect(screen.getByRole('button', { name: 'Add funds' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Release funds' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Archive' })).toBeInTheDocument()
  })

  it('does not expose money operations after the lifecycle is archived', () => {
    const { container } = render(
      <GoalFundingActions goal={{ ...goal, lifecycle_state: 'archived' }} />
    )

    expect(container).toBeEmptyDOMElement()
  })
})
