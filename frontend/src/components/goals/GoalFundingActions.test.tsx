import type { TransactionEditorDialog } from '@/components/transactions/TransactionEditorDialog'
import { fireEvent, render, screen } from '@testing-library/react'
import type { ComponentProps } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const transactionDialogMock = vi.hoisted(() => vi.fn())
const goalFundsApiMocks = vi.hoisted(() => ({
  preview: vi.fn(),
  move: vi.fn(),
  setBalanceInclusion: vi.fn(),
}))

vi.mock('@/components/goals/GoalFundingArchiveDialog', () => ({
  GoalFundingArchiveDialog: () => <div>Archive funded Goal</div>,
}))

vi.mock('@/components/goals/api', () => ({
  usePreviewGoalFunds: () => ({ mutateAsync: goalFundsApiMocks.preview }),
  useMoveGoalFunds: () => ({ mutateAsync: goalFundsApiMocks.move }),
  useSetGoalFundingBalanceInclusion: () => ({
    mutate: goalFundsApiMocks.setBalanceInclusion,
    isPending: false,
    error: null,
  }),
}))

vi.mock('@/components/transactions/TransactionEditorDialog', () => ({
  TransactionEditorDialog: (props: ComponentProps<typeof TransactionEditorDialog>) => {
    transactionDialogMock(props)
    return props.open ? <dialog open>Transaction transfer</dialog> : null
  },
}))

import { GoalFundingActions, GoalFundingManagementMenu } from './GoalFundingActions'

const goal = {
  id: 'goal-trip',
  lifecycle_state: 'active',
  definition: { id: 'goal-definition-1', title: 'Japan trip' },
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
    attributed_amount: '12500',
    include_account_balance: false,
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
  beforeEach(() => {
    transactionDialogMock.mockClear()
    goalFundsApiMocks.preview.mockReset()
    goalFundsApiMocks.move.mockReset()
    goalFundsApiMocks.setBalanceInclusion.mockReset()
    goalFundsApiMocks.preview.mockResolvedValue({
      write_payload: { goal_id: goal.id, direction: 'contribution' },
    })
    goalFundsApiMocks.move.mockResolvedValue({ success: true, message: 'Added' })
  })

  function renderActions(props: Partial<ComponentProps<typeof GoalFundingActions>> = {}) {
    return render(
      <MemoryRouter>
        <GoalFundingActions goal={goal} {...props} />
      </MemoryRouter>
    )
  }

  it('keeps deposit and withdrawal direct and groups management actions into a menu', () => {
    renderActions()

    expect(screen.getByRole('button', { name: 'Deposit' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Withdraw' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'More funding actions' })).toHaveTextContent('Manage')
    expect(screen.queryByRole('button', { name: 'Archive goal' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'More funding actions' }))
    expect(screen.getByRole('button', { name: 'Archive goal' })).toBeInTheDocument()
  })

  it('groups binding management inside the secondary action menu', () => {
    const onChangeBinding = vi.fn()
    const onRemoveBinding = vi.fn()
    renderActions({ onChangeBinding, onRemoveBinding })

    fireEvent.click(screen.getByRole('button', { name: 'More funding actions' }))
    fireEvent.click(screen.getByRole('button', { name: 'Change account' }))
    expect(onChangeBinding).toHaveBeenCalledOnce()

    fireEvent.click(screen.getByRole('button', { name: 'More funding actions' }))
    fireEvent.click(screen.getByRole('button', { name: 'Unlink account' }))
    expect(onRemoveBinding).toHaveBeenCalledOnce()
  })

  it('moves account-balance inclusion into the management menu', () => {
    renderActions({
      goal: {
        ...goal,
        funding: { ...goal.funding, funding_mode: 'existing' },
      },
    })

    expect(
      screen.queryByRole('switch', { name: 'Include account balance' })
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'More funding actions' }))
    const balanceOption = screen.getByRole('button', { name: 'Include account balance' })
    expect(balanceOption).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(balanceOption)
    expect(goalFundsApiMocks.setBalanceInclusion).toHaveBeenCalledWith(
      expect.objectContaining({
        include_account_balance: true,
        expected_state: expect.objectContaining({
          lifecycle_state: goal.lifecycle_state,
          funding_binding_revision: goal.funding.binding_revision,
        }),
        idempotency_key: expect.stringContaining(`goal:${goal.id}:balance-inclusion:`),
      })
    )
  })

  it('supports moving the original management menu to a custom trigger', () => {
    const onChangeBinding = vi.fn()
    const onRemoveBinding = vi.fn()
    render(
      <MemoryRouter>
        <GoalFundingManagementMenu
          goal={goal}
          onChangeBinding={onChangeBinding}
          onRemoveBinding={onRemoveBinding}
          trigger={<button type="button">Funding account</button>}
        />
        <GoalFundingActions goal={goal} showManagementMenu={false} />
      </MemoryRouter>
    )

    expect(screen.queryByRole('button', { name: 'More funding actions' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Funding account' }))
    fireEvent.click(screen.getByRole('button', { name: 'Unlink account' }))
    expect(onRemoveBinding).toHaveBeenCalledOnce()
    expect(onChangeBinding).not.toHaveBeenCalled()
  })

  it('opens the shared transfer composer once with the Goal account fixed on the correct side', () => {
    renderActions()

    fireEvent.click(screen.getByRole('button', { name: 'Deposit' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('Transaction transfer')
    expect(transactionDialogMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        open: true,
        initialType: 'transfer',
        initialSourceAccountId: null,
        initialDestinationAccountId: 'goal-account',
        initialDescription: 'Add funds to Japan trip',
        lockType: true,
        lockSourceAccount: false,
        lockDestinationAccount: true,
      })
    )

    transactionDialogMock.mock.lastCall?.[0].onOpenChange(false)
    fireEvent.click(screen.getByRole('button', { name: 'Withdraw' }))
    expect(transactionDialogMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        open: true,
        initialType: 'transfer',
        initialSourceAccountId: 'goal-account',
        initialDestinationAccountId: null,
        initialDescription: 'Release funds from Japan trip',
        lockType: true,
        lockSourceAccount: true,
        lockDestinationAccount: false,
      })
    )
  })

  it('does not expose money operations after the lifecycle is archived', () => {
    const { container } = render(
      <MemoryRouter>
        <GoalFundingActions goal={{ ...goal, lifecycle_state: 'archived' }} />
      </MemoryRouter>
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('submits the editable transfer amount through the Goal command owner', async () => {
    renderActions()
    fireEvent.click(screen.getByRole('button', { name: 'Deposit' }))

    const createRequest = transactionDialogMock.mock.lastCall?.[0].createRequest
    await createRequest({
      type: 'transfer',
      amount: 275.5,
      currency: 'HKD',
      description: 'Add funds to Japan trip',
      date: '2026-08-14',
      source_account_id: 'source-account',
      destination_account_id: 'goal-account',
    })

    expect(goalFundsApiMocks.preview).toHaveBeenCalledWith({
      account_id: 'source-account',
      amount: '275.5',
    })
    expect(goalFundsApiMocks.move).toHaveBeenCalledWith(
      expect.objectContaining({
        write_payload: { goal_id: goal.id, direction: 'contribution' },
        idempotency_key: expect.stringContaining(`goal:${goal.id}:contribution:`),
      })
    )
  })
})
