import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  previewBinding: vi.fn(),
  bind: vi.fn(),
  transition: vi.fn(),
  createReset: vi.fn(),
  previewBindingReset: vi.fn(),
  bindReset: vi.fn(),
  transitionReset: vi.fn(),
  createError: null as Error | null,
  bindError: null as Error | null,
  previewBindingError: null as Error | null,
  commands: [] as string[],
}))

vi.mock('@/components/goals/api', () => ({
  useCreateGoal: () => ({
    mutateAsync: mocks.create,
    reset: mocks.createReset,
    isPending: false,
    error: mocks.createError,
  }),
  useBindGoalFunding: () => ({
    mutateAsync: mocks.bind,
    reset: mocks.bindReset,
    isPending: false,
    error: mocks.bindError,
  }),
  usePreviewGoalFundingBinding: () => ({
    mutateAsync: mocks.previewBinding,
    reset: mocks.previewBindingReset,
    isPending: false,
    error: mocks.previewBindingError,
  }),
  useTransitionGoalLifecycle: () => ({
    mutateAsync: mocks.transition,
    reset: mocks.transitionReset,
    isPending: false,
    error: null,
  }),
  useGoalFactorCatalog: () => ({
    data: { factors: [] },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }),
}))

vi.mock('@/components/transactions/api', () => ({
  useAccountsForType: () => ({
    data: { source_accounts: [], destination_accounts: [] },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }),
}))

import { GoalCreateDialog, goalFactorSetValidationError } from './GoalCreateDialog'

const createdGoal = {
  id: 'goal-created',
  lifecycle_state: 'draft' as const,
  allowed_lifecycle_targets: ['active', 'archived'] as const,
  definition: { id: 'definition-1' },
  funding: null,
}

const boundGoal = {
  ...createdGoal,
  funding: { binding_revision: 1 },
}

async function configureFundingOnlyGoal({ active = false }: { active?: boolean } = {}) {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Title'), 'Japan trip')
  if (active) {
    await user.click(screen.getAllByRole('combobox')[1])
    await user.click(screen.getByRole('option', { name: 'Active' }))
  }
  await user.click(screen.getByRole('button', { name: 'Remove factor' }))
  await user.click(screen.getByRole('button', { name: 'Add funding' }))
  return user
}

describe('GoalCreateDialog command sequence', () => {
  beforeEach(() => {
    mocks.create.mockReset()
    mocks.previewBinding.mockReset()
    mocks.bind.mockReset()
    mocks.transition.mockReset()
    mocks.createReset.mockReset()
    mocks.previewBindingReset.mockReset()
    mocks.bindReset.mockReset()
    mocks.transitionReset.mockReset()
    mocks.createError = null
    mocks.previewBindingError = null
    mocks.bindError = null
    mocks.commands.length = 0
    mocks.create.mockImplementation(async () => {
      mocks.commands.push('create')
      return { goal: createdGoal }
    })
    mocks.previewBinding.mockImplementation(async () => {
      mocks.commands.push('preview-bind')
      return {
        can_execute: true,
        blockers: [],
        funding_mode: 'virtual',
        selected_account_id: null,
        expected_state: {
          definition_revision_id: 'definition-1',
          lifecycle_state: 'draft',
          funding_binding_revision: null,
        },
      }
    })
    mocks.bind.mockImplementation(async () => {
      mocks.commands.push('bind')
      return { goal: boundGoal }
    })
    mocks.transition.mockImplementation(async () => {
      mocks.commands.push('transition')
      return { goal: { ...boundGoal, lifecycle_state: 'active' } }
    })
  })

  it('creates the definition first, binds without repeating currency, and leaves funding moves explicit', async () => {
    const onCreated = vi.fn()
    const onOpenChange = vi.fn()
    render(
      <GoalCreateDialog
        open
        defaultCurrency="HKD"
        onCreated={onCreated}
        onOpenChange={onOpenChange}
      />
    )
    const user = await configureFundingOnlyGoal()

    await user.click(screen.getByRole('button', { name: 'Create goal' }))

    await waitFor(() => expect(mocks.bind).toHaveBeenCalledOnce())
    expect(mocks.commands).toEqual(['create', 'preview-bind', 'bind'])
    expect(mocks.create).toHaveBeenCalledWith({
      idempotency_key: expect.any(String),
      definition: {
        title: 'Japan trip',
        purpose: undefined,
        importance: 'standard',
        effective_from: expect.any(String),
        factors: [],
        funding_plan: { currency: 'HKD', target_amount: null },
      },
    })
    expect(mocks.bind).toHaveBeenCalledWith({
      goal_id: 'goal-created',
      binding: {
        funding_mode: 'virtual',
        idempotency_key: expect.any(String),
        expected_state: {
          definition_revision_id: 'definition-1',
          lifecycle_state: 'draft',
          funding_binding_revision: null,
        },
      },
    })
    expect(mocks.transition).not.toHaveBeenCalled()
    expect(onCreated).toHaveBeenCalledWith('goal-created')
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('retries from a failed binding without creating the Goal twice, then activates last', async () => {
    mocks.bind.mockImplementationOnce(async () => {
      mocks.commands.push('bind-failed')
      mocks.bindError = new Error('Binding failed')
      throw mocks.bindError
    })
    const onOpenChange = vi.fn()
    render(<GoalCreateDialog open defaultCurrency="HKD" onOpenChange={onOpenChange} />)
    const user = await configureFundingOnlyGoal({ active: true })

    await user.click(screen.getByRole('button', { name: 'Create goal' }))
    expect(await screen.findByRole('button', { name: 'Retry funding binding' })).toBeEnabled()
    expect(screen.getByText('Binding failed')).toBeInTheDocument()
    expect(screen.getAllByRole('combobox')[2]).toBeEnabled()

    await user.click(screen.getByRole('button', { name: 'Retry funding binding' }))

    await waitFor(() => expect(mocks.transition).toHaveBeenCalledOnce())
    expect(mocks.commands).toEqual([
      'create',
      'preview-bind',
      'bind-failed',
      'preview-bind',
      'bind',
      'transition',
    ])
    expect(mocks.create).toHaveBeenCalledOnce()
    expect(mocks.bind).toHaveBeenCalledTimes(2)
    expect(mocks.transition).toHaveBeenCalledWith({
      goal_id: 'goal-created',
      idempotency_key: expect.any(String),
      expected_state: {
        definition_revision_id: 'definition-1',
        lifecycle_state: 'draft',
        funding_binding_revision: 1,
      },
      to_state: 'active',
      reason: 'Activated after Goal setup completed',
    })
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('replays an unconfirmed create with the same idempotency key', async () => {
    mocks.create.mockReset()
    mocks.create.mockImplementationOnce(async () => {
      mocks.commands.push('create-unconfirmed')
      mocks.createError = new Error('Connection lost')
      throw mocks.createError
    })
    mocks.create.mockImplementationOnce(async () => {
      mocks.commands.push('create-replayed')
      return { goal: createdGoal }
    })
    render(<GoalCreateDialog open defaultCurrency="HKD" onOpenChange={vi.fn()} />)
    const user = await configureFundingOnlyGoal()

    await user.click(screen.getByRole('button', { name: 'Create goal' }))
    expect(await screen.findByRole('button', { name: 'Retry goal creation' })).toBeEnabled()
    const firstKey = mocks.create.mock.calls[0][0].idempotency_key

    await user.click(screen.getByRole('button', { name: 'Retry goal creation' }))
    await waitFor(() => expect(mocks.create).toHaveBeenCalledTimes(2))

    expect(mocks.create.mock.calls[1][0].idempotency_key).toBe(firstKey)
    expect(mocks.commands).toEqual([
      'create-unconfirmed',
      'create-replayed',
      'preview-bind',
      'bind',
    ])
  })

  it('rejects informational-only and duplicate canonical factor identities before transport', () => {
    const factor = {
      metric_key: 'liquidity_coverage_months',
      scope: { type: 'ledger' as const },
      window: { kind: 'trailing_months' as const, months: 3 },
      enabled: true,
      presentation_role: 'primary' as const,
      health_effect: 'informational' as const,
      direction: 'at_least' as const,
      healthy_boundary: '6',
      critical_boundary: '4',
    }

    expect(goalFactorSetValidationError([factor])).toMatch(/at least one required/i)
    expect(
      goalFactorSetValidationError([
        { ...factor, health_effect: 'required' },
        { ...factor, presentation_role: 'supporting', health_effect: 'required' },
      ])
    ).toBe('Factor 2 repeats the same metric, scope, and window.')
    expect(
      goalFactorSetValidationError([
        { ...factor, health_effect: 'required' },
        {
          ...factor,
          window: { kind: 'trailing_months', months: 12 },
          presentation_role: 'supporting',
          health_effect: 'required',
        },
      ])
    ).toBeNull()
  })
})
