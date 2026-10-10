import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  preview: vi.fn(),
  bind: vi.fn(),
  rebind: vi.fn(),
  unbind: vi.fn(),
}))

const mutation = (mutateAsync: ReturnType<typeof vi.fn>) => ({
  mutateAsync,
  isPending: false,
  error: null,
})

vi.mock('@/components/goals/api', () => ({
  usePreviewGoalFundingBinding: () => mutation(mocks.preview),
  useBindGoalFunding: () => mutation(mocks.bind),
  useRebindGoalFunding: () => mutation(mocks.rebind),
  useUnbindGoalFunding: () => mutation(mocks.unbind),
}))

vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: () => ({
    data: { source_accounts: [], destination_accounts: [] },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }),
}))

vi.mock('@/components/accounts/AccountIdentityPicker', () => ({
  uniqueRealAssetAccounts: () => [],
  AccountIdentityPicker: () => <div>Funding account picker</div>,
}))

import { GoalFundingBindingDialog } from './GoalFundingBindingDialog'
import type { Goal } from './api'

const goal: Goal = {
  id: 'goal-trip',
  lifecycle_state: 'draft',
  allowed_lifecycle_targets: ['active', 'archived'],
  definition: {
    id: 'goal-trip-definition',
    revision_number: 1,
    title: 'Japan trip',
    purpose: null,
    priority: 'medium',
    effective_from: '2026-08-07',
    factors: [],
    funding_plan: { currency: 'JPY', target_amount: '500000' },
    metadata: {},
    recorded_at: '2026-08-07T00:00:00Z',
  },
  assessment: null,
  funding: null,
  created_at: '2026-08-07T00:00:00Z',
  updated_at: '2026-08-07T00:00:00Z',
}

describe('GoalFundingBindingDialog', () => {
  beforeEach(() => {
    mocks.preview.mockReset().mockResolvedValue({
      can_execute: true,
      blockers: [],
      funding_mode: 'virtual',
      selected_account_id: null,
      expected_state: {
        definition_revision_id: 'goal-trip-definition',
        lifecycle_state: 'draft',
        funding_binding_revision: null,
      },
    })
    mocks.bind.mockReset().mockResolvedValue({})
    mocks.rebind.mockReset().mockResolvedValue({})
    mocks.unbind.mockReset().mockResolvedValue({})
  })

  it('binds a virtual account using the definition-owned plan currency', async () => {
    const onClose = vi.fn()
    render(<GoalFundingBindingDialog goal={goal} action="bind" onClose={onClose} />)

    expect(screen.getByText('JPY')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Bind account' }))

    await waitFor(() => expect(mocks.bind).toHaveBeenCalledOnce())
    expect(mocks.bind).toHaveBeenCalledWith({
      goal_id: 'goal-trip',
      binding: {
        funding_mode: 'virtual',
        include_account_balance: false,
        idempotency_key: expect.any(String),
        expected_state: {
          definition_revision_id: 'goal-trip-definition',
          lifecycle_state: 'draft',
          funding_binding_revision: null,
        },
      },
    })
    expect(onClose).toHaveBeenCalledOnce()
  })

  it('keeps unbinding as its own operational command', async () => {
    const onClose = vi.fn()
    const boundGoal: Goal = {
      ...goal,
      funding: {
        binding_revision: 2,
        funding_mode: 'virtual',
        funding_account: {
          id: 'goal-trip-account',
          name: 'Japan trip account',
          currency_code: 'JPY',
          is_virtual: true,
          current_balance: '0',
        },
        current_amount: '0',
        attributed_amount: '0',
        include_account_balance: false,
        status: 'below_target',
        source_breakdown: [],
        availability: 'available',
        as_of: '2026-08-07',
        captured_at: '2026-08-07T23:59:59Z',
        source_record_key: 'goal-trip:funding:2',
        source_revision: 'ledger@1',
        scope_payload: {
          scope_kind: 'goal_funding_progress',
          ledger_id: 'ledger-1',
          goal_id: 'goal-trip',
          definition_revision_id: 'goal-trip-definition',
          binding_revision: 2,
          funding_account_id: 'goal-trip-account',
          currency: 'JPY',
          as_of: '2026-08-07',
          evaluator_version: 'goal-funding-v1',
        },
        scope_fingerprint: 'a'.repeat(64),
        evaluator_version: 'goal-funding-v1',
      },
    }
    render(<GoalFundingBindingDialog goal={boundGoal} action="unbind" onClose={onClose} />)

    mocks.preview.mockResolvedValueOnce({
      can_execute: true,
      blockers: [],
      funding_mode: null,
      selected_account_id: null,
      expected_state: {
        definition_revision_id: 'goal-trip-definition',
        lifecycle_state: 'draft',
        funding_binding_revision: 2,
      },
    })

    await userEvent.click(screen.getByRole('button', { name: 'Remove binding' }))

    await waitFor(() => expect(mocks.unbind).toHaveBeenCalledOnce())
    expect(mocks.unbind).toHaveBeenCalledWith({
      idempotency_key: expect.any(String),
      expected_state: {
        definition_revision_id: 'goal-trip-definition',
        lifecycle_state: 'draft',
        funding_binding_revision: 2,
      },
      reason: 'Removed from Goals workspace',
    })
    expect(mocks.bind).not.toHaveBeenCalled()
    expect(mocks.rebind).not.toHaveBeenCalled()
  })

  it('offers the two atomic rebind outcomes plus cancel', () => {
    const boundGoal: Goal = {
      ...goal,
      funding: {
        binding_revision: 2,
        funding_mode: 'virtual',
        funding_account: {
          id: 'goal-trip-account',
          name: 'Japan trip account',
          currency_code: 'JPY',
          is_virtual: true,
          current_balance: '5000',
        },
        current_amount: '5000',
        attributed_amount: '5000',
        include_account_balance: false,
        status: 'below_target',
        source_breakdown: [],
        availability: 'available',
        as_of: '2026-08-14',
        captured_at: '2026-08-14T00:00:00Z',
        source_record_key: 'goal-funding-progress:goal-trip:2',
        source_revision: 'funding-revision-2',
        scope_payload: {
          scope_kind: 'goal_funding_progress',
          ledger_id: 'ledger-1',
          goal_id: 'goal-trip',
          definition_revision_id: 'goal-trip-definition',
          binding_revision: 2,
          funding_account_id: 'goal-trip-account',
          currency: 'JPY',
          as_of: '2026-08-14',
          evaluator_version: 'goal-funding-progress@1',
        },
        scope_fingerprint: 'scope-2',
        evaluator_version: 'goal-funding-progress@1',
      },
    }

    render(<GoalFundingBindingDialog goal={boundGoal} action="rebind" onClose={vi.fn()} />)

    expect(screen.getByRole('button', { name: 'Move to new account' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Return to sources' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
  })
})
