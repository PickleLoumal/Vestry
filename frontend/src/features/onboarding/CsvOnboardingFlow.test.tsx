import '@testing-library/jest-dom/vitest'
import { screen, render as testingRender, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { UserApiError } from '@/lib/userClient'
import { makeSession } from '../csv-import/storyMocks'
import { CsvOnboardingFlow } from './CsvOnboardingFlow'

const credentials = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), delete: vi.fn() }))
vi.mock('@/lib/userClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/userClient')>()),
  userClient: credentials,
}))

function render(element: ReactElement) {
  return testingRender(<MemoryRouter>{element}</MemoryRouter>)
}

describe('CsvOnboardingFlow', () => {
  it('counts card debt in net cash but excludes other loans from credit utilization', () => {
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="review"
        prefill={{
          reportingCurrency: 'HKD',
          averageMonthlyIncome: '0',
          averageMonthlyExpenses: '28000.25',
          accounts: [
            {
              name: 'Everyday',
              accountType: 'asset',
              currencyCode: 'HKD',
              cardNetwork: 'generic',
              openingBalance: 50000.25,
            },
            {
              name: 'Visa',
              accountType: 'credit_card',
              currencyCode: 'HKD',
              cardNetwork: 'visa',
              openingBalance: -5000.25,
              creditCard: { credit_limit: 30000 },
            },
            {
              name: 'Loan',
              accountType: 'liability',
              currencyCode: 'HKD',
              cardNetwork: 'generic',
              openingBalance: -10000,
            },
          ],
        }}
      />
    )
    expect(screen.getByText('Net cash').nextElementSibling).toHaveTextContent('35,000.00 HKD')
    expect(screen.getByText('Credit utilization').nextElementSibling).toHaveTextContent('16.7%')
    expect(screen.getByText('Savings rate').nextElementSibling).toHaveTextContent('—')
    expect(
      within(screen.getByRole('region', { name: 'Accounts' })).getByLabelText('-5,000.25 HKD')
    ).toBeInTheDocument()
  })

  it('lets a saved duplicate-name draft be corrected before checkpointing and completing', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn().mockResolvedValue(undefined)
    const onComplete = vi.fn().mockResolvedValue(undefined)
    const account = {
      name: 'test',
      accountType: 'asset' as const,
      currencyCode: 'HKD',
      cardNetwork: 'generic' as const,
      openingBalance: 100,
    }
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="review"
        prefill={{ accounts: [account, { ...account, name: ' TEST ', cardLast4: '1234' }] }}
        onCheckpoint={onCheckpoint}
        onComplete={onComplete}
      />
    )
    await user.click(screen.getByRole('button', { name: 'Finish' }))
    expect(screen.getAllByRole('alert')).toHaveLength(2)
    const profileCard = screen.getByTestId('financial-profile-card')
    expect(within(profileCard).getAllByRole('alert')).toHaveLength(2)
    expect(onComplete).not.toHaveBeenCalled()
    const name = screen.getByRole('textbox', { name: 'Account 2 name' })
    expect(name).toHaveAccessibleDescription('Choose a different account name.')
    expect(name.parentElement?.lastElementChild).toHaveAttribute('role', 'alert')
    await user.clear(name)
    expect(name).toHaveAccessibleDescription('Enter an account name.')
    await user.type(name, 'Savings')
    expect(name).toHaveValue('Savings')
    expect(name).not.toHaveAccessibleDescription()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Finish' }))
    await waitFor(() => expect(onComplete).toHaveBeenCalledOnce())
    expect(onCheckpoint).toHaveBeenCalledWith(
      'review',
      expect.objectContaining({
        accounts: [account, { ...account, name: 'Savings', cardLast4: '1234' }],
      }),
      expect.anything()
    )
    expect(onCheckpoint.mock.invocationCallOrder[0]).toBeLessThan(
      onComplete.mock.invocationCallOrder[0]
    )
    expect(onComplete.mock.calls[0][0]).toEqual(onCheckpoint.mock.calls[0][1])
  })

  it('shows structured validation messages and preserves the review for retry', async () => {
    const user = userEvent.setup()
    const onComplete = vi
      .fn()
      .mockRejectedValueOnce(
        new UserApiError(422, '[object Object]', {
          detail: {
            code: 'invalid_stage_draft',
            validation_errors: [{ msg: 'Value error, reporting currency is invalid' }],
          },
        })
      )
      .mockResolvedValue(undefined)
    render(
      <CsvOnboardingFlow initialSource="manual" initialStep="review" onComplete={onComplete} />
    )
    await user.click(screen.getByRole('button', { name: 'Finish' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('reporting currency is invalid')
    await user.click(screen.getByRole('button', { name: 'Finish' }))
    await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(2))
  })

  it('rejects a duplicate account name while adding another account', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{
          accounts: [
            { name: 'test', accountType: 'asset', currencyCode: 'HKD', cardNetwork: 'generic' },
          ],
          reportingCurrency: 'HKD',
        }}
        onCheckpoint={onCheckpoint}
      />
    )
    await user.type(screen.getByLabelText('Card number'), '1234')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), ' TEST ')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(
      await screen.findByText('An account with this name already exists. Choose a different name.')
    ).toBeVisible()
    expect(onCheckpoint).not.toHaveBeenCalled()
  })

  beforeEach(() => {
    credentials.get.mockReset().mockResolvedValue({ configured: {} })
    credentials.put.mockReset().mockResolvedValue({ configured: { deepseek: true } })
    credentials.delete.mockReset().mockResolvedValue(undefined)
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener() {},
      removeEventListener() {},
    }))
    // jsdom has no canvas renderer; source-contract checks cover the lens pixels.
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  })

  it('keeps profile setup inside the same onboarding flow when continuing', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    const { container } = render(
      <CsvOnboardingFlow
        initialStep="profile-setup"
        accountEmail="demo@vestry.local"
        includeProfileSetup
        onCheckpoint={onCheckpoint}
      />
    )

    const flow = container.querySelector('main')
    expect(screen.getByRole('heading', { name: 'Welcome to Vestry' })).toBeVisible()
    expect(screen.getByText('demo@vestry.local')).toBeVisible()
    expect(screen.getByRole('slider', { name: 'Age' })).toHaveAttribute('aria-valuetext', '25–34')
    expect(screen.getByRole('combobox', { name: 'Employment' })).toBeVisible()

    screen.getByRole('slider', { name: 'Age' }).focus()
    await user.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}')
    expect(screen.getByRole('slider', { name: 'Age' })).toHaveAttribute('aria-valuetext', '55–64')
    expect(screen.getByText('55–64', { selector: 'output' })).toBeVisible()

    await user.type(screen.getByLabelText('What should we call you?'), 'Jane Smith')
    await user.click(screen.getByRole('combobox', { name: 'Employment' }))
    await user.click(screen.getByText('Employed'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Connect your AI providers' })).toBeVisible()
    })
    expect(container.querySelector('main')).toBe(flow)
    expect(onCheckpoint).toHaveBeenCalledWith(
      'api-keys',
      expect.objectContaining({ ageBand: '55–64' }),
      undefined
    )

    await user.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Welcome to Vestry' })).toBeVisible()
    })
    expect(container.querySelector('main')).toBe(flow)
    expect(screen.getByRole('slider', { name: 'Age' })).toHaveAttribute('aria-valuetext', '55–64')
  })

  it('starts by asking whether the user has a CSV', () => {
    render(<CsvOnboardingFlow />)

    expect(screen.getByRole('heading', { name: 'How would you like to start?' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Upload a file' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Start from blank' })).toBeVisible()
  })

  it('restores the key step, saves credentials separately, and checkpoints no secrets', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    render(
      <CsvOnboardingFlow initialStep="api-keys" includeProfileSetup onCheckpoint={onCheckpoint} />
    )
    await user.type(screen.getByLabelText('DeepSeek API key'), 'test-secret-not-a-real-key')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'How would you like to start?' })).toBeVisible()
    )
    expect(credentials.put).toHaveBeenCalledWith('/provider-credentials/deepseek', {
      apiKey: 'test-secret-not-a-real-key',
    })
    expect(onCheckpoint).toHaveBeenCalledWith('source', expect.anything(), undefined)
    expect(JSON.stringify(onCheckpoint.mock.calls)).not.toContain('test-secret-not-a-real-key')
  })

  it('allows key setup later without writing credentials', async () => {
    const user = userEvent.setup()
    render(<CsvOnboardingFlow initialStep="api-keys" />)
    await user.click(screen.getByRole('button', { name: 'Set up later' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'How would you like to start?' })).toBeVisible()
    )
    expect(credentials.put).not.toHaveBeenCalled()
  })

  it('can prefill the first manual account for the interactive story', async () => {
    const user = userEvent.setup()
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        manualAccountPrefill={{
          name: 'HSBC One',
          accountType: 'asset',
          currencyCode: 'HKD',
          openingBalance: 125000,
          cardNetwork: 'visa',
          cardLast4: '1234',
        }}
      />
    )

    expect(screen.queryByRole('button', { name: 'Skip' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('Card number')).toHaveValue('1234')
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveTextContent('HKD')
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(await screen.findByLabelText('Account name')).toHaveValue('HSBC One')
    expect(screen.getByLabelText('Balance')).toHaveValue('125,000')
  })

  it('skips an unfinished additional account while retaining saved accounts', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    const savedAccount = {
      name: 'Main account',
      accountType: 'asset' as const,
      currencyCode: 'HKD',
      openingBalance: 100,
      cardLast4: '1234',
    }
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{ accounts: [savedAccount], reportingCurrency: 'HKD' }}
        onCheckpoint={onCheckpoint}
      />
    )
    expect(screen.getByRole('heading', { name: 'Add your second account' })).toBeVisible()
    await user.type(screen.getByLabelText('Card number'), '5678')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), 'Unfinished account')
    await user.click(screen.getByRole('button', { name: 'Skip' }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Choose a category template' })).toBeVisible()
    })
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'categories',
      expect.objectContaining({
        accounts: [savedAccount],
      }),
      expect.anything()
    )
  })

  it('uses the same financial form without CSV prefill', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    const onConfirmCsvCategories = vi.fn()
    render(
      <CsvOnboardingFlow
        onCheckpoint={onCheckpoint}
        onConfirmCsvCategories={onConfirmCsvCategories}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Start from blank' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByRole('navigation', { name: 'Account setup steps' })).toBeVisible()
    })
    expect(screen.getByRole('heading', { name: 'Add your first account' })).toBeVisible()
    expect(screen.getByLabelText('Card number')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Type' })).toBeVisible()
    expect(screen.getByRole('combobox', { name: 'Currency' })).toBeVisible()

    await user.type(screen.getByLabelText('Card number'), '1234')
    await user.click(screen.getByRole('combobox', { name: 'Currency' }))
    await user.click(screen.getByText('HKD'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByLabelText('Account name')).toBeVisible()
    })
    await user.type(screen.getByLabelText('Account name'), 'Main account')
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByRole('switch', { name: 'Create more' })).not.toBeChecked()
    })
    await user.click(screen.getByRole('switch', { name: 'Create more' }))
    expect(screen.getByRole('heading', { name: 'Add your first account' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Add your second account' })).toBeVisible()
    })
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'manual-account',
      expect.objectContaining({
        accounts: [expect.objectContaining({ name: 'Main account' })],
      }),
      undefined
    )
    await user.type(screen.getByLabelText('Card number'), '5678')
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveTextContent('HKD')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), 'Savings account')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(await screen.findByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Choose a category template' })).toBeVisible()
    })
    expect(screen.getByRole('button', { name: /Essentials.*categories/ })).toBeVisible()
    expect(screen.getByRole('button', { name: /Detailed lifestyle.*categories/ })).toBeVisible()

    await user.click(screen.getByRole('button', { name: /Essentials.*categories/ }))
    expect(screen.getByRole('complementary', { name: 'Template preview' })).toBeVisible()
    await waitFor(() => {
      expect(screen.getByRole('tree', { name: 'Strategy preview' })).toBeVisible()
    })
    expect(screen.getByText('Employment income')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Use template' }))

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: 'Establish your monthly cash flow' })
      ).toBeVisible()
    })
    expect(onConfirmCsvCategories).not.toHaveBeenCalled()
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'financial-picture',
      expect.objectContaining({
        source: 'manual',
        categoryTree: expect.arrayContaining([expect.objectContaining({ name: 'Housing' })]),
      }),
      undefined
    )
    expect(screen.getByLabelText('Average monthly income')).toHaveValue('')
    expect(screen.getByLabelText('Average monthly spending')).toHaveValue('')
  })

  it('shows CSV-derived values as editable fields', async () => {
    const user = userEvent.setup()
    render(
      <CsvOnboardingFlow
        initialSource="csv"
        initialStep="financial-picture"
        prefill={{
          reportingCurrency: 'HKD',
          averageMonthlyIncome: '48,600',
          averageMonthlyExpenses: '31,240',
          incomeStability: 'stable',
          cashFlowAvailability: 'available',
          cashFlowCompleteMonths: 6,
        }}
      />
    )

    const income = screen.getByLabelText('Average monthly income')
    expect(income).toHaveValue('48,600')
    expect(income.parentElement).toHaveTextContent('HKD')
    expect(
      screen.getByText(
        'Calculated from 6 complete months using transaction-date FX. Update where needed.'
      )
    ).toBeVisible()
    await user.clear(income)
    await user.type(income, '50000')
    expect(income).toHaveValue('50,000')
  })

  it('clears CSV-derived amounts when reporting currency changes', async () => {
    const user = userEvent.setup()
    render(
      <CsvOnboardingFlow
        initialSource="csv"
        initialStep="financial-picture"
        prefill={{
          reportingCurrency: 'HKD',
          averageMonthlyIncome: '48,600',
          averageMonthlyExpenses: '31,240',
          incomeStability: 'stable',
          cashFlowAvailability: 'available',
          cashFlowCompleteMonths: 6,
        }}
      />
    )

    await user.click(screen.getByRole('combobox', { name: 'Reporting currency' }))
    await user.click(screen.getByRole('button', { name: 'CNY' }))

    expect(screen.getByLabelText('Average monthly income')).toHaveValue('')
    expect(screen.getByLabelText('Average monthly spending')).toHaveValue('')
    expect(screen.getByText('Enter averages in your selected reporting currency.')).toBeVisible()

    await user.click(screen.getByRole('combobox', { name: 'Reporting currency' }))
    await user.click(screen.getByRole('button', { name: 'HKD' }))
    expect(screen.getByLabelText('Average monthly income')).toHaveValue('48,600')
    expect(screen.getByRole('radio', { name: 'Stable' })).toBeChecked()
  })

  it('does not open custom selections when their field titles are clicked', async () => {
    const user = userEvent.setup()
    render(<CsvOnboardingFlow initialSource="manual" initialStep="financial-picture" />)

    const currency = screen.getByRole('combobox', { name: 'Reporting currency' })
    const stable = screen.getByRole('radio', { name: 'Stable' })

    await user.click(screen.getByText('Reporting currency'))
    expect(currency).toHaveAttribute('aria-expanded', 'false')

    await user.click(screen.getByText('Income stability'))
    expect(stable).not.toBeChecked()
  })

  it('reuses the existing CSV account confirmation and merge surface', () => {
    render(
      <CsvOnboardingFlow
        initialSource="csv"
        initialStep="accounts"
        prefill={{
          accountImportSession: makeSession({
            id: 'onboarding-accounts-test',
          }),
        }}
      />
    )

    expect(screen.getByTestId('csv-accounts-confirm')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Confirm the accounts in this file' })).toBeVisible()
    expect(screen.getByText('HSBC One')).toBeVisible()
  })

  it('reuses detected CSV categories as an editable confirmation tree', () => {
    render(
      <CsvOnboardingFlow
        initialSource="csv"
        initialStep="categories"
        prefill={{
          accountImportSession: makeSession({ id: 'onboarding-categories-test' }),
        }}
      />
    )

    expect(screen.getByTestId('csv-categories-confirm')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Review your categories' })).toBeVisible()
    expect(screen.getByText('Dining out')).toBeVisible()
    expect(screen.queryByText('Choose your categories')).not.toBeInTheDocument()
  })

  it('submits the collected values without budget or goal fields', async () => {
    const user = userEvent.setup()
    const onComplete = vi.fn()
    render(
      <CsvOnboardingFlow initialSource="manual" initialStep="review" onComplete={onComplete} />
    )

    expect(screen.queryByText(/budget/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/goal/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Finish' }))

    expect(onComplete).toHaveBeenCalledOnce()
    const submittedValues = onComplete.mock.calls[0]?.[0]
    expect(submittedValues).not.toHaveProperty('housingStatus')
    expect(submittedValues).not.toHaveProperty('householdResponsibilities')
    expect(submittedValues).not.toHaveProperty('riskPosture')
    expect(submittedValues).not.toHaveProperty('offLedgerAssets')
    await waitFor(() => {
      expect(
        screen.getByRole('heading', {
          name: 'Master your personal finances to build lasting wealth.',
        })
      ).toBeVisible()
      expect(screen.getByRole('button', { name: 'Continue' })).toBeVisible()
    })
  })

  it('presents the review as a financial profile with calculated metrics and account balances', () => {
    render(
      <CsvOnboardingFlow
        initialSource="csv"
        initialStep="review"
        prefill={{
          reportingCurrency: 'HKD',
          averageMonthlyIncome: '48,600',
          averageMonthlyExpenses: '31,240',
          incomeStability: 'stable',
          accountSummaries: [
            {
              name: 'HSBC One',
              accountType: 'asset',
              currencyCode: 'HKD',
              balance: 125000,
            },
          ],
        }}
      />
    )

    expect(screen.queryByText('Your financial starting point')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Your profile' })).toBeVisible()
    expect(screen.queryByText('Setup')).not.toBeInTheDocument()
    expect(screen.queryByText('Manual')).not.toBeInTheDocument()
    expect(screen.getByLabelText('17,360.00 HKD')).toBeVisible()
    expect(screen.getByText('35.7%')).toHaveClass('onboarding-detail')
    expect(screen.getByText('4.0 months')).toHaveClass('onboarding-detail')
    expect(screen.getByText('HSBC One')).toBeVisible()
    expect(screen.getAllByLabelText('125,000.00 HKD')).toHaveLength(2)
    expect(screen.getByLabelText('Financial metrics')).toHaveClass('sm:grid-cols-3')

    const profileCard = screen.getByTestId('financial-profile-card')
    expect(profileCard.querySelector('article')).toHaveClass('onboarding-typography')
    expect(within(profileCard).getByRole('heading', { name: 'Your profile' })).toHaveClass(
      'onboarding-title'
    )
    expect(within(profileCard).queryByText('Employment')).not.toBeInTheDocument()
    expect(screen.getByTestId('financial-profile-identity')).toHaveClass(
      'flex',
      'flex-col',
      'gap-1.5'
    )
    expect(screen.getByTestId('financial-profile-avatar')).toHaveClass('border-4', 'border-white')
    const profileCover = screen.getByTestId('financial-profile-cover')
    expect(profileCover).toHaveClass('rounded-[20px]')
    expect(profileCover.getAttribute('style')).toContain('radial-gradient')
    expect(profileCover.parentElement).toHaveClass('p-3')
    expect(within(profileCard).getByRole('heading', { name: 'Accounts' })).toBeVisible()
    expect(within(profileCard).queryByText('1 account included')).not.toBeInTheDocument()
    expect(within(profileCard).queryByRole('button', { name: 'Finish' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Finish' })).toBeVisible()
  })
})
