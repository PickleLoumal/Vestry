import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SavingsGoalActions } from './SavingsGoalActions'

async function chooseAccount(
  user: ReturnType<typeof userEvent.setup>,
  label: string,
  accountName: string
) {
  await user.click(screen.getByRole('combobox', { name: label }))
  await user.click(screen.getByRole('option', { name: new RegExp(accountName, 'i') }))
}

const mocks = vi.hoisted(() => ({
  previewFunds: vi.fn(),
  moveFunds: vi.fn(),
  previewArchive: vi.fn(),
  archiveGoal: vi.fn(),
  resetPreviewFunds: vi.fn(),
  resetMoveFunds: vi.fn(),
  resetPreviewArchive: vi.fn(),
  resetArchiveGoal: vi.fn(),
  useAccountsForType: vi.fn(),
  usePreviewGoalFunds: vi.fn(),
  useMoveGoalFunds: vi.fn(),
}))

vi.mock('@/components/goals/api', () => ({
  usePreviewGoalFunds: mocks.usePreviewGoalFunds,
  useMoveGoalFunds: mocks.useMoveGoalFunds,
  usePreviewSavingsGoalArchive: () => ({
    mutate: mocks.previewArchive,
    reset: mocks.resetPreviewArchive,
    isPending: false,
    error: null,
  }),
  useArchiveSavingsGoal: () => ({
    mutate: mocks.archiveGoal,
    reset: mocks.resetArchiveGoal,
    isPending: false,
    error: null,
  }),
}))

vi.mock('@/components/transactions/api', () => ({
  useAccountsForType: mocks.useAccountsForType,
}))

const goal = {
  id: 'goal-trip',
  title: 'Japan trip',
  status: 'active',
  savings: {
    funding_mode: 'virtual' as const,
    funding_account: {
      id: 'goal-account',
      name: 'Japan trip account',
      currency_code: 'HKD',
      is_virtual: true,
      current_balance: 12_500,
    },
    target_amount: 50_000,
    current_amount: 12_500,
    percentage: 25,
    funded: false,
    source_breakdown: [
      {
        source_id: 'source-row-usd',
        account_id: 'account-usd',
        account_name: 'USD checking',
        contributed_amount: 12_500,
        outstanding_amount: 12_500,
      },
    ],
  },
}

describe('SavingsGoalActions', () => {
  beforeEach(() => {
    for (const mock of Object.values(mocks)) mock.mockReset()
    mocks.useAccountsForType.mockReturnValue({
      data: {
        source_accounts: [
          {
            id: 'account-hkd',
            name: 'HSBC current',
            type: 'asset',
            currency_code: 'HKD',
            current_balance: 20_000,
          },
          {
            id: 'account-usd',
            name: 'USD checking',
            type: 'asset',
            currency_code: 'USD',
            current_balance: 2_000,
          },
        ],
        destination_accounts: [],
      },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    })
    mocks.usePreviewGoalFunds.mockReturnValue({
      mutate: mocks.previewFunds,
      reset: mocks.resetPreviewFunds,
      isPending: false,
      error: null,
    })
    mocks.useMoveGoalFunds.mockReturnValue({
      mutate: mocks.moveFunds,
      reset: mocks.resetMoveFunds,
      isPending: false,
      error: null,
    })
  })

  it('previews a cross-currency contribution and reuses its idempotency key on retry', async () => {
    const user = userEvent.setup()
    mocks.previewFunds.mockImplementation((_request, options) =>
      options.onSuccess({
        direction: 'contribution',
        source_account_id: 'account-usd',
        source_account_name: 'USD checking',
        source_currency: 'USD',
        destination_account_id: 'goal-account',
        destination_account_name: 'Japan trip account',
        destination_currency: 'HKD',
        source_amount: 100,
        system_fx_rate: 7.8,
        estimated_settled_amount: 780,
        is_cross_currency: true,
        requires_settlement_confirmation: true,
        rate_source: 'ledger_fx',
      })
    )

    render(<SavingsGoalActions goal={goal} />)

    await user.click(screen.getByRole('button', { name: 'Add funds' }))
    expect(mocks.usePreviewGoalFunds).toHaveBeenCalledWith('goal-trip', 'contribution')
    expect(mocks.useMoveGoalFunds).toHaveBeenCalledWith('goal-trip', 'contribution')
    await chooseAccount(user, 'From', 'USD checking')
    await user.type(screen.getByLabelText('Amount'), '100')
    await user.click(screen.getByRole('button', { name: 'Review transfer' }))

    expect(mocks.previewFunds).toHaveBeenCalledWith(
      { account_id: 'account-usd', amount: 100 },
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
    expect(screen.getByLabelText('100 USD')).toBeInTheDocument()
    expect(screen.getByText(/System quote: 1 USD = 7.8 HKD/)).toBeInTheDocument()

    await user.clear(screen.getByLabelText('Executed FX rate'))
    await user.type(screen.getByLabelText('Executed FX rate'), '7.7')
    await user.type(screen.getByLabelText('FX fee'), '2.50')
    await user.click(screen.getByRole('button', { name: 'Confirm contribution' }))
    await user.click(screen.getByRole('button', { name: 'Confirm contribution' }))

    expect(mocks.moveFunds).toHaveBeenCalledTimes(2)
    const firstRequest = mocks.moveFunds.mock.calls[0][0]
    const secondRequest = mocks.moveFunds.mock.calls[1][0]
    expect(firstRequest).toMatchObject({
      account_id: 'account-usd',
      amount: 100,
      settled_amount: 770,
      executed_fx_rate: 7.7,
      fx_fee_amount: 2.5,
      fx_fee_currency: 'USD',
    })
    expect(firstRequest.idempotency_key).toEqual(expect.any(String))
    expect(secondRequest.idempotency_key).toBe(firstRequest.idempotency_key)
  })

  it('uses the goal account amount as the source when releasing to any real asset currency', async () => {
    const user = userEvent.setup()
    mocks.previewFunds.mockImplementation((_request, options) =>
      options.onSuccess({
        direction: 'release',
        source_account_id: 'goal-account',
        source_account_name: 'Japan trip account',
        source_currency: 'HKD',
        destination_account_id: 'account-usd',
        destination_account_name: 'USD checking',
        destination_currency: 'USD',
        source_amount: 780,
        system_fx_rate: 0.128205,
        estimated_settled_amount: 100,
        is_cross_currency: true,
        requires_settlement_confirmation: true,
        rate_source: 'ledger_fx',
      })
    )

    render(<SavingsGoalActions goal={goal} />)

    await user.click(screen.getByRole('button', { name: 'Release funds' }))
    expect(mocks.usePreviewGoalFunds).toHaveBeenCalledWith('goal-trip', 'release')
    expect(mocks.useMoveGoalFunds).toHaveBeenCalledWith('goal-trip', 'release')
    await chooseAccount(user, 'To', 'USD checking')
    expect(screen.getByText('Available in Goal account')).toBeInTheDocument()
    expect(screen.getByLabelText('12,500 HKD')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Amount'), '780')
    await user.click(screen.getByRole('button', { name: 'Review transfer' }))
    await user.click(screen.getByRole('button', { name: 'Confirm release' }))

    expect(mocks.moveFunds).toHaveBeenCalledWith(
      expect.objectContaining({
        account_id: 'account-usd',
        amount: 780,
        settled_amount: 100,
      }),
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
  })

  it('blocks a release that exceeds the visible Goal account balance', async () => {
    const user = userEvent.setup()
    render(<SavingsGoalActions goal={goal} />)

    await user.click(screen.getByRole('button', { name: 'Release funds' }))
    await chooseAccount(user, 'To', 'USD checking')
    await user.type(screen.getByLabelText('Amount'), '12501')
    await user.click(screen.getByRole('button', { name: 'Review transfer' }))

    expect(screen.getByRole('alert')).toHaveTextContent('Release exceeds the Goal account balance')
    expect(mocks.previewFunds).not.toHaveBeenCalled()
  })

  it('previews archive return legs before confirming per-leg FX values', async () => {
    const user = userEvent.setup()
    mocks.previewArchive.mockImplementation((_request, options) =>
      options.onSuccess({
        funding_mode: 'virtual',
        current_amount: 12_500,
        currency: 'HKD',
        can_archive: true,
        blockers: [],
        return_legs: [
          {
            source_id: 'source-row-usd',
            original_account_id: 'account-usd',
            original_account_name: 'USD checking',
            destination_account_id: 'account-usd',
            destination_account_name: 'USD checking',
            source_amount: 12_500,
            source_currency: 'HKD',
            destination_currency: 'USD',
            system_fx_rate: 0.128,
            estimated_settled_amount: 1_600,
            is_cross_currency: true,
            requires_replacement: false,
          },
        ],
      })
    )

    render(<SavingsGoalActions goal={goal} />)

    await user.click(screen.getByRole('button', { name: 'Archive' }))
    await user.click(screen.getByRole('button', { name: 'Review archive' }))

    expect(mocks.previewArchive).toHaveBeenCalledWith(
      { replacement_account_ids: {} },
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
    expect(screen.getAllByLabelText('12,500 HKD')).toHaveLength(2)
    expect(screen.getByText(/System quote: 1 HKD = 0.128 USD/)).toBeInTheDocument()

    await user.clear(screen.getByLabelText('USD checking return amount'))
    await user.type(screen.getByLabelText('USD checking return amount'), '1580')
    await user.click(screen.getByRole('button', { name: 'Confirm archive' }))

    expect(mocks.archiveGoal).toHaveBeenCalledWith(
      {
        replacement_account_ids: {},
        fx_overrides: {
          'source-row-usd': {
            settled_amount: 1_580,
            executed_fx_rate: 0.1264,
          },
        },
      },
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
  })

  it('rejects an archive settled amount that exceeds the destination currency precision', async () => {
    const user = userEvent.setup()
    mocks.previewArchive.mockImplementation((_request, options) =>
      options.onSuccess({
        funding_mode: 'virtual',
        current_amount: 12_500,
        currency: 'HKD',
        can_archive: true,
        blockers: [],
        return_legs: [
          {
            source_id: 'source-row-jpy',
            original_account_id: 'account-usd',
            original_account_name: 'JPY reserve',
            destination_account_id: 'account-usd',
            destination_account_name: 'JPY reserve',
            source_amount: 12_500,
            source_currency: 'HKD',
            destination_currency: 'JPY',
            system_fx_rate: 19,
            estimated_settled_amount: 237_500,
            is_cross_currency: true,
            requires_replacement: false,
          },
        ],
      })
    )

    render(<SavingsGoalActions goal={goal} />)
    await user.click(screen.getByRole('button', { name: 'Archive' }))
    await user.click(screen.getByRole('button', { name: 'Review archive' }))
    await user.clear(screen.getByLabelText('JPY reserve return amount'))
    await user.type(screen.getByLabelText('JPY reserve return amount'), '237500.5')
    await user.click(screen.getByRole('button', { name: 'Confirm archive' }))

    expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid return amount')
    expect(mocks.archiveGoal).not.toHaveBeenCalled()
  })

  it('explains that an empty virtual Goal account closes without a return transfer', async () => {
    const user = userEvent.setup()
    mocks.previewArchive.mockImplementation((_request, options) =>
      options.onSuccess({
        funding_mode: 'virtual',
        current_amount: 0,
        currency: 'HKD',
        can_archive: true,
        blockers: [],
        return_legs: [],
      })
    )

    render(
      <SavingsGoalActions
        goal={{
          ...goal,
          savings: {
            ...goal.savings,
            current_amount: 0,
            funding_account: { ...goal.savings.funding_account, current_balance: 0 },
          },
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: 'Archive' }))
    await user.click(screen.getByRole('button', { name: 'Review archive' }))

    expect(
      screen.getByText('No funds need to be returned. The Goal account will close.')
    ).toBeInTheDocument()
    expect(screen.queryByText(/existing account will only be unlinked/i)).not.toBeInTheDocument()
  })

  it('uses an archive-preview blocker to collect a replacement source account', async () => {
    const user = userEvent.setup()
    mocks.previewArchive.mockImplementation((_request, options) =>
      options.onSuccess({
        funding_mode: 'virtual',
        current_amount: 12_500,
        currency: 'HKD',
        can_archive: false,
        blockers: ['Replacement account required for source USD checking'],
        return_legs: [
          {
            source_id: 'source-row-usd',
            original_account_id: null,
            original_account_name: 'USD checking',
            destination_account_id: null,
            destination_account_name: null,
            source_amount: 12_500,
            source_currency: 'HKD',
            destination_currency: 'HKD',
            system_fx_rate: 1,
            estimated_settled_amount: 12_500,
            is_cross_currency: false,
            requires_replacement: true,
          },
        ],
      })
    )

    render(<SavingsGoalActions goal={goal} />)
    await user.click(screen.getByRole('button', { name: 'Archive' }))
    await user.click(screen.getByRole('button', { name: 'Review archive' }))
    await chooseAccount(user, 'Return USD checking funds to', 'HSBC current')
    await user.click(screen.getByRole('button', { name: 'Review archive' }))

    expect(mocks.previewArchive).toHaveBeenLastCalledWith(
      { replacement_account_ids: { 'source-row-usd': 'account-hkd' } },
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
  })
})
