import '@testing-library/jest-dom/vitest'
import { screen, render as testingRender, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { CARD_ARTWORK } from '@/components/accounts/card-art/catalogue'
import { UserApiError } from '@/lib/userClient'
import { makeSession } from '../csv-import/storyMocks'
import {
  CsvOnboardingFlow,
  type CsvOnboardingPrefill,
  type CsvOnboardingValues,
} from './CsvOnboardingFlow'

const credentials = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), delete: vi.fn() }))
vi.mock('@/lib/userClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/userClient')>()),
  userClient: credentials,
}))

// NumberFlow's browser-only custom element is not registered in jsdom.
vi.mock('@number-flow/react', () => ({
  default: ({
    value,
    locales,
    format,
    suffix,
  }: {
    value: number
    locales?: string
    format?: Intl.NumberFormatOptions
    suffix?: string
  }) => (
    <span>
      {new Intl.NumberFormat(locales, format).format(value)}
      {suffix}
    </span>
  ),
}))

function render(element: ReactElement) {
  return testingRender(<MemoryRouter>{element}</MemoryRouter>)
}

describe('CsvOnboardingFlow', () => {
  it('previews current setup data under its step and keeps step navigation available', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    render(
      <CsvOnboardingFlow
        includeProfileSetup
        initialStep="profile-setup"
        initialSource="manual"
        prefill={{
          preferredName: 'Jane',
          accounts: [
            { name: 'Everyday', accountType: 'asset', currencyCode: 'HKD', cardNetwork: 'visa' },
            { name: 'Savings', accountType: 'asset', currencyCode: 'HKD', cardNetwork: 'generic' },
          ],
          categories: [
            'Housing',
            'Food',
            'Transport',
            'Health',
            'Lifestyle',
            'Family',
            'Travel',
            'Income',
            'Employment income',
            'Business income',
            'Investment income',
          ],
        }}
        onCheckpoint={onCheckpoint}
      />
    )

    const name = screen.getByLabelText('What should we call you?')
    await user.clear(name)
    await user.type(name, 'Alex')
    const profileStep = screen.getByRole('button', { name: 'Go to step 1: Profile' })
    await user.hover(profileStep)
    expect(profileStep).toHaveAccessibleDescription('Alex')
    expect(screen.queryByText(/Step 1 ·/)).not.toBeInTheDocument()

    const providersStep = screen.getByRole('button', { name: 'Go to step 2: AI providers' })
    await user.hover(providersStep)
    expect(screen.getByRole('img', { name: 'TypeSafe and DeepSeek' })).toBeInTheDocument()
    expect(profileStep).not.toHaveAttribute('aria-describedby')

    const accountsStep = screen.getByRole('button', { name: 'Go to step 3: Add accounts' })
    await user.hover(accountsStep)
    expect(accountsStep).toHaveAccessibleDescription('Everyday Savings')
    expect(screen.queryByRole('img', { name: 'TypeSafe and DeepSeek' })).not.toBeInTheDocument()

    const categoriesStep = screen.getByRole('button', { name: 'Go to step 4: Categories' })
    await user.hover(categoriesStep)
    expect(categoriesStep).toHaveAccessibleDescription('Essentials')
    expect(screen.queryByText('Housing')).not.toBeInTheDocument()
    await user.unhover(categoriesStep)
    expect(categoriesStep).not.toHaveAttribute('aria-describedby')

    await user.click(accountsStep)
    await waitFor(() => expect(accountsStep).toHaveAttribute('aria-current', 'step'))
    expect(onCheckpoint).toHaveBeenCalledWith(
      'manual-account',
      expect.objectContaining({ preferredName: 'Alex' }),
      expect.anything()
    )
  })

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
        prefill={{ timezone: 'Asia/Hong_Kong' }}
        onCheckpoint={onCheckpoint}
      />
    )

    const flow = container.querySelector('main')
    expect(screen.getByRole('heading', { name: 'Welcome to Vestry' })).toBeVisible()
    expect(screen.getByText('demo@vestry.local')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Timezone' })).toHaveTextContent('UTC+08:00')

    await user.click(screen.getByRole('button', { name: 'Timezone' }))
    await user.click(screen.getByRole('button', { name: 'Closest city' }))
    await user.type(screen.getByRole('textbox', { name: 'Search time zones' }), 'Tokyo')
    await user.click(screen.getByRole('button', { name: /Japan \/ Tokyo.*UTC\+09:00/i }))
    await user.click(screen.getByRole('button', { name: 'Use time zone' }))
    expect(screen.getByRole('button', { name: 'Timezone' })).toHaveTextContent('Japan / Tokyo')

    await user.type(screen.getByLabelText('What should we call you?'), 'Jane Smith')
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Connect your AI providers' })).toBeVisible()
    })
    expect(container.querySelector('main')).toBe(flow)
    expect(onCheckpoint).toHaveBeenCalledWith(
      'api-keys',
      expect.objectContaining({ preferredName: 'Jane Smith', timezone: 'Asia/Tokyo' }),
      { timezone: 'Asia/Hong_Kong' }
    )

    await user.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Welcome to Vestry' })).toBeVisible()
    })
    expect(container.querySelector('main')).toBe(flow)
    expect(screen.getByLabelText('What should we call you?')).toHaveValue('Jane Smith')
    expect(screen.getByRole('button', { name: 'Timezone' })).toHaveTextContent('Japan / Tokyo')
  })

  it('starts with a blank account instead of asking for a source', () => {
    render(<CsvOnboardingFlow />)

    expect(screen.getByRole('heading', { name: 'Add your first account' })).toBeVisible()
    expect(screen.getByLabelText('Card number')).toHaveValue('')
    expect(screen.queryByRole('button', { name: /Go to step \d+: source/ })).not.toBeInTheDocument()
  })

  it('restores the key step, saves credentials separately, and checkpoints no secrets', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    credentials.get.mockResolvedValue({ configured: { typesafe: true } })
    render(
      <CsvOnboardingFlow initialStep="api-keys" includeProfileSetup onCheckpoint={onCheckpoint} />
    )
    await user.type(screen.getByLabelText('DeepSeek API key'), 'test-secret-not-a-real-key')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Add your first account' })).toBeVisible()
    )
    expect(credentials.put).toHaveBeenCalledWith('/provider-credentials/deepseek', {
      apiKey: 'test-secret-not-a-real-key',
    })
    expect(onCheckpoint).toHaveBeenCalledWith(
      'manual-account',
      expect.objectContaining({ source: 'manual' }),
      undefined
    )
    expect(JSON.stringify(onCheckpoint.mock.calls)).not.toContain('test-secret-not-a-real-key')
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Connect your AI providers' })).toBeVisible()
    )
  })

  it('requires provider keys before leaving key setup', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    render(<CsvOnboardingFlow initialStep="api-keys" onCheckpoint={onCheckpoint} />)
    expect(screen.queryByRole('button', { name: 'Set up later' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByRole('heading', { name: 'Connect your AI providers' })).toBeVisible()
    expect(screen.getByRole('alert')).toHaveTextContent('Configure both API keys')
    expect(onCheckpoint).not.toHaveBeenCalled()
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
    expect(screen.queryByRole('list', { name: 'Added accounts' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New account' })).not.toBeInTheDocument()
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
      cardNetwork: 'visa' as const,
      cardArtId: CARD_ARTWORK[0].id,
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
    const addedAccounts = screen.getByRole('list', { name: 'Added accounts' })
    expect(within(addedAccounts).getByText('Main account')).toBeVisible()
    expect(within(addedAccounts).getByLabelText('100.00 HKD')).toBeVisible()
    expect(addedAccounts.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-art',
      CARD_ARTWORK[0].id
    )
    await user.type(screen.getByLabelText('Card number'), '5678')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), 'Unfinished account')
    expect(screen.getByRole('list', { name: 'Added accounts' })).toBe(addedAccounts)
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

  it('retains unfinished cards across switches and reloads, and replaces edited accounts in place', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    const accounts = [
      {
        name: 'Main account',
        accountType: 'asset' as const,
        currencyCode: 'HKD',
        openingBalance: 100,
        cardLast4: '1234',
        cardNetwork: 'visa' as const,
      },
      {
        name: 'Savings',
        accountType: 'asset' as const,
        currencyCode: 'HKD',
        openingBalance: 500,
        cardLast4: '9876',
        cardNetwork: 'generic' as const,
      },
    ]
    const view = render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{ accounts, reportingCurrency: 'HKD' }}
        onCheckpoint={onCheckpoint}
      />
    )
    await user.type(screen.getByLabelText('Card number'), '5678')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), 'Unfinished')
    await user.type(screen.getByLabelText('Balance'), '1234.50')
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.clear(await screen.findByLabelText('Card number'))
    await user.type(screen.getByLabelText('Card number'), '56')
    await user.click(screen.getByRole('button', { name: 'Edit fields for Main account' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('1234')
    expect(screen.getByRole('button', { name: 'Edit Main account' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Edit Main account' })).toHaveAttribute(
      'aria-current',
      'true'
    )
    const activeThumbnail = screen
      .getByRole('button', { name: 'Edit Main account' })
      .querySelector('[data-card-thumbnail]')!
    await user.click(screen.getByRole('button', { name: 'Graphite' }))
    expect((activeThumbnail as HTMLElement).style.getPropertyValue('--card-face-color')).toBe(
      '#414247'
    )
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    const art = CARD_ARTWORK[0]
    await user.click(
      screen.getByRole('button', {
        name: `${art.name} · ${art.source || 'Card artwork'} · ${art.country}`,
      })
    )
    expect(activeThumbnail).toHaveAttribute('data-card-art', art.id)
    expect(
      within(screen.getByRole('button', { name: 'Edit Unfinished' })).getByText('Drafted')
    ).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Edit Savings' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('9876')
    const completedCard = screen.getByRole('button', { name: 'Edit Main account' })
    expect(within(completedCard).queryByText('Drafted')).not.toBeInTheDocument()
    expect(completedCard.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-art',
      art.id
    )
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'manual-account',
      expect.objectContaining({
        accounts: [
          expect.objectContaining({ ...accounts[0], cardColor: 'graphite', cardArtId: art.id }),
          accounts[1],
        ],
        accountDrafts: [
          expect.objectContaining({
            form: expect.objectContaining({ name: 'Unfinished', cardLast4: '56' }),
          }),
        ],
      }),
      expect.anything()
    )
    await user.click(screen.getByRole('button', { name: 'Edit Main account' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    const balance = await screen.findByLabelText('Balance')
    await user.clear(balance)
    await user.type(balance, '200')
    await user.click(screen.getByRole('button', { name: 'Edit Savings' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('9876')
    await user.click(screen.getByRole('button', { name: 'Edit Main account' }))
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Account name')).toHaveValue('Main account')
    expect(screen.getByLabelText('Balance')).toHaveValue('200')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Choose a category template' })).toBeVisible()
    )
    const checkpoint = onCheckpoint.mock.calls.at(-1)?.[1] as CsvOnboardingValues
    expect(checkpoint.accounts).toEqual([
      expect.objectContaining({
        name: 'Main account',
        openingBalance: 200,
        cardColor: 'graphite',
        cardArtId: art.id,
      }),
      accounts[1],
    ])
    expect(checkpoint.accountDrafts).toHaveLength(1)
    view.unmount()
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{
          accounts: checkpoint.accounts,
          accountDrafts: checkpoint.accountDrafts,
          reportingCurrency: 'HKD',
        }}
        onCheckpoint={onCheckpoint}
      />
    )
    expect(screen.getByLabelText('Card number')).toHaveValue('56')
    expect(screen.getByRole('button', { name: 'Edit Unfinished' })).toBeDisabled()
    expect(
      within(screen.getByRole('button', { name: 'Edit Main account' })).queryByText('Drafted')
    ).not.toBeInTheDocument()
    await user.clear(screen.getByLabelText('Card number'))
    await user.type(screen.getByLabelText('Card number'), '5678')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Account name')).toHaveValue('Unfinished')
    expect(screen.getByLabelText('Balance')).toHaveValue('1,234.50')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Choose a category template' })).toBeVisible()
    )
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'categories',
      expect.objectContaining({
        accounts: [
          expect.objectContaining({ name: 'Main account', openingBalance: 200 }),
          expect.objectContaining({ name: 'Savings' }),
          expect.objectContaining({ name: 'Unfinished', openingBalance: 1234.5 }),
        ],
        accountDrafts: [],
      }),
      expect.anything()
    )
  })

  it('deletes saved and drafted cards without losing edits or changing the wrong account', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    const accounts = [
      {
        name: 'Main',
        accountType: 'asset' as const,
        currencyCode: 'HKD',
        openingBalance: 100,
        cardLast4: '1234',
        cardNetwork: 'visa' as const,
      },
      {
        name: 'Savings',
        accountType: 'asset' as const,
        currencyCode: 'HKD',
        openingBalance: 500,
        cardLast4: '9876',
        cardNetwork: 'generic' as const,
      },
    ]
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{ accounts, reportingCurrency: 'HKD' }}
        onCheckpoint={onCheckpoint}
      />
    )
    await user.type(screen.getByLabelText('Card number'), '5678')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), 'Unfinished')
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.clear(await screen.findByLabelText('Card number'))
    await user.type(screen.getByLabelText('Card number'), '56')
    await user.click(screen.getByRole('button', { name: 'Edit fields for Savings' }))
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    const balance = await screen.findByLabelText('Balance')
    await user.clear(balance)
    await user.type(balance, '600')

    onCheckpoint.mockRejectedValueOnce(new Error('offline'))
    await user.click(screen.getByRole('button', { name: 'Delete Main' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Your progress could not be saved')
    expect(screen.getByLabelText('Balance')).toHaveValue('600')
    expect(screen.getByRole('button', { name: 'Delete Main' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: 'Delete Main' }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Delete Main' })).not.toBeInTheDocument()
    )
    expect(screen.getByLabelText('Account name')).toHaveValue('Savings')
    expect(screen.getByLabelText('Balance')).toHaveValue('600')
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'manual-account',
      expect.objectContaining({
        accounts: [expect.objectContaining({ name: 'Savings', openingBalance: 600 })],
        accountDrafts: [
          expect.objectContaining({
            form: expect.objectContaining({ name: 'Unfinished', cardLast4: '56' }),
          }),
        ],
      }),
      expect.anything()
    )

    await user.click(screen.getByRole('button', { name: 'Edit fields for Unfinished' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('56')
    await user.click(screen.getByRole('button', { name: 'Delete Unfinished' }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Delete Unfinished' })).not.toBeInTheDocument()
    )
    expect(screen.getByLabelText('Card number')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Edit fields for Savings' }))
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Account name')).toHaveValue('Savings')
    expect(screen.getByLabelText('Balance')).toHaveValue('600')

    await user.click(screen.getByRole('button', { name: 'Delete Savings' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Add your first account' })).toBeVisible()
    )
    expect(screen.getByLabelText('Card number')).toHaveValue('')
    await waitFor(() =>
      expect(screen.queryByRole('list', { name: 'Added accounts' })).not.toBeInTheDocument()
    )
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'manual-account',
      expect.objectContaining({ accounts: [], accountDrafts: [] }),
      expect.anything()
    )
  })

  it('keeps remaining drafts visible after deleting the last added account and returning', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    credentials.get.mockResolvedValue({ configured: { typesafe: true, deepseek: true } })
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{
          accounts: [
            {
              name: 'Main',
              accountType: 'asset',
              currencyCode: 'HKD',
              openingBalance: 100,
              cardLast4: '1234',
              cardNetwork: 'visa',
            },
          ],
          reportingCurrency: 'HKD',
        }}
        onCheckpoint={onCheckpoint}
      />
    )
    expect(screen.getByLabelText('Account count')).toHaveTextContent('1')
    await user.type(screen.getByLabelText('Card number'), '5678')
    expect(screen.getByLabelText('Account count')).toHaveTextContent('2')
    expect(screen.getByRole('button', { name: 'Edit Untitled account' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'New account' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Account name'), 'Unfinished')
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.clear(await screen.findByLabelText('Card number'))
    await user.type(screen.getByLabelText('Card number'), '56')
    await user.click(screen.getByRole('button', { name: 'Edit fields for Main' }))
    await user.click(await screen.findByRole('button', { name: 'Delete Main' }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Delete Main' })).not.toBeInTheDocument()
    )
    expect(screen.getByRole('list', { name: 'Added accounts' })).toBeVisible()
    expect(screen.getByLabelText('Account count')).toHaveTextContent('1')
    expect(screen.getByRole('button', { name: 'Edit Unfinished' })).toBeEnabled()
    expect(screen.getByLabelText('Card number')).toHaveValue('')

    await user.click(screen.getByRole('button', { name: 'Back' }))
    await screen.findByRole('heading', { name: 'Connect your AI providers' })
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('')
    expect(screen.getByLabelText('Account count')).toHaveTextContent('1')
    expect(screen.getByRole('button', { name: 'Edit Unfinished' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Delete Main' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Edit Unfinished' }))
    await user.clear(await screen.findByLabelText('Card number'))
    await user.type(screen.getByLabelText('Card number'), '5678')
    await user.click(screen.getByRole('button', { name: 'New account' }))
    await waitFor(() => expect(screen.getByLabelText('Card number')).toHaveValue(''))
    expect(screen.getByLabelText('Account count')).toHaveTextContent('1')
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Edit Unfinished' })).toBeEnabled()
    )
    expect(
      within(screen.getByRole('button', { name: 'Edit Unfinished' })).queryByText('Drafted')
    ).not.toBeInTheDocument()
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'manual-account',
      expect.objectContaining({
        accounts: [expect.objectContaining({ name: 'Unfinished', cardLast4: '5678' })],
        accountDrafts: [],
      }),
      expect.anything()
    )
    await user.click(screen.getByRole('button', { name: 'Delete Unfinished' }))
    await waitFor(() =>
      expect(screen.queryByRole('list', { name: 'Added accounts' })).not.toBeInTheDocument()
    )
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await screen.findByRole('heading', { name: 'Connect your AI providers' })
    await user.click(await screen.findByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('')
    expect(screen.queryByRole('list', { name: 'Added accounts' })).not.toBeInTheDocument()
    expect(onCheckpoint).toHaveBeenLastCalledWith(
      'manual-account',
      expect.objectContaining({ accounts: [], accountDrafts: [] }),
      expect.anything()
    )
  })

  it('keeps the current editor when a card switch cannot be saved', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi
      .fn()
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValue(undefined)
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="manual-account"
        prefill={{
          accounts: [
            {
              name: 'Main',
              accountType: 'asset',
              currencyCode: 'HKD',
              cardNetwork: 'generic',
              cardLast4: '1234',
            },
          ],
          reportingCurrency: 'HKD',
        }}
        onCheckpoint={onCheckpoint}
      />
    )
    await user.type(screen.getByLabelText('Card number'), '56')
    await user.click(screen.getByRole('button', { name: 'Edit Main' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Your progress could not be saved')
    expect(screen.getByLabelText('Card number')).toHaveValue('56')
    await user.click(screen.getByRole('button', { name: 'Edit Main' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('1234')
    await user.click(screen.getByRole('button', { name: 'Edit Untitled account' }))
    expect(await screen.findByLabelText('Card number')).toHaveValue('56')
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
        accountDrafts: [],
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

  it('restores category selection after confirmation, step jumps, and a saved draft reload', async () => {
    const user = userEvent.setup()
    const onCheckpoint = vi.fn()
    const view = render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="categories"
        onCheckpoint={onCheckpoint}
      />
    )
    expect(screen.getByRole('button', { name: 'Use template' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: /Essentials.*categories/ }))
    await user.click(screen.getByRole('button', { name: 'Use template' }))
    await screen.findByLabelText('Average monthly income')

    const categoriesStep = screen.getByRole('button', { name: /Go to step \d+: Categories/ })
    await user.click(categoriesStep)
    expect(await screen.findByRole('button', { name: /Essentials.*categories/ })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Use template' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: /Detailed lifestyle.*categories/ }))
    await user.hover(categoriesStep)
    expect(categoriesStep).toHaveAccessibleDescription('Detailed lifestyle')
    await user.click(screen.getByRole('button', { name: /Go to step \d+: Cash flow/ }))
    await screen.findByLabelText('Average monthly income')
    const saved = onCheckpoint.mock.lastCall?.[1] as CsvOnboardingValues
    expect(saved.categories).toContain('Rent or mortgage')
    await user.click(categoriesStep)
    expect(
      await screen.findByRole('button', { name: /Detailed lifestyle.*categories/ })
    ).toHaveAttribute('aria-pressed', 'true')

    view.unmount()
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="categories"
        prefill={{ categoryTree: saved.categoryTree, categories: saved.categories }}
      />
    )
    expect(screen.getByRole('button', { name: /Detailed lifestyle.*categories/ })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Use template' })).toBeEnabled()
  })

  it.each(['manual', 'csv'] as const)(
    'keeps %s cash flow after Continue and reconfirming categories',
    async (source) => {
      const user = userEvent.setup()
      const onCheckpoint = vi.fn()
      const view = render(
        <CsvOnboardingFlow
          includeProfileSetup
          initialSource={source}
          initialStep="financial-picture"
          prefill={{
            reportingCurrency: '',
            averageMonthlyIncome: '',
            averageMonthlyExpenses: '',
            incomeStability: 'stable',
          }}
          onConfirmCsvCategories={async () => ({
            reportingCurrency: 'HKD',
            averageMonthlyIncome: '1000',
            averageMonthlyExpenses: '500',
            incomeStability: 'stable',
          })}
          onCheckpoint={onCheckpoint}
        />
      )
      await user.click(screen.getByRole('combobox', { name: 'Reporting currency' }))
      await user.click(screen.getByText('HKD'))
      await user.type(screen.getByLabelText('Average monthly income'), '25000')
      await user.type(screen.getByLabelText('Average monthly spending'), '10000')
      await user.click(screen.getByRole('radio', { name: 'Somewhat variable' }))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
      await screen.findByTestId('financial-profile-card')
      expect(onCheckpoint).toHaveBeenLastCalledWith(
        'review',
        expect.objectContaining({
          reportingCurrency: 'HKD',
          averageMonthlyIncome: '25,000',
          averageMonthlyExpenses: '10,000',
          incomeStability: 'somewhat_variable',
        }),
        expect.anything()
      )
      await user.click(screen.getByRole('button', { name: 'Back' }))
      expect(await screen.findByLabelText('Average monthly income')).toHaveValue('25,000')
      await user.click(screen.getByRole('button', { name: 'Back' }))
      await user.click(await screen.findByRole('button', { name: /Essentials.*categories/ }))
      await user.click(screen.getByRole('button', { name: 'Use template' }))
      expect(await screen.findByLabelText('Average monthly income')).toHaveValue('25,000')
      expect(screen.getByLabelText('Average monthly spending')).toHaveValue('10,000')
      expect(screen.getByRole('combobox', { name: 'Reporting currency' })).toHaveTextContent('HKD')
      expect(screen.getByRole('radio', { name: 'Somewhat variable' })).toBeChecked()
      const saved = onCheckpoint.mock.lastCall?.[1] as CsvOnboardingValues
      view.unmount()
      render(
        <CsvOnboardingFlow
          initialSource={source}
          initialStep="financial-picture"
          prefill={{
            ...saved,
            incomeStability: saved.incomeStability as CsvOnboardingPrefill['incomeStability'],
          }}
        />
      )
      expect(screen.getByLabelText('Average monthly income')).toHaveValue('25,000')
      expect(screen.getByLabelText('Average monthly spending')).toHaveValue('10,000')
      expect(screen.getByRole('combobox', { name: 'Reporting currency' })).toHaveTextContent('HKD')
      expect(screen.getByRole('radio', { name: 'Somewhat variable' })).toBeChecked()
    }
  )

  it('shows the rolling savings rate only after both amounts and handles deficits and zero income', async () => {
    const user = userEvent.setup()
    render(<CsvOnboardingFlow initialSource="manual" initialStep="financial-picture" />)
    const income = screen.getByLabelText('Average monthly income')
    const spending = screen.getByLabelText('Average monthly spending')
    expect(screen.queryByRole('status', { name: /Savings rate/ })).not.toBeInTheDocument()

    await user.type(income, '25000')
    expect(screen.queryByRole('status', { name: /Savings rate/ })).not.toBeInTheDocument()
    await user.type(spending, '17500')
    const rate = screen.getByRole('status', { name: 'Savings rate: 30.0%' })
    expect(rate).toHaveTextContent('30.0%')

    await user.clear(spending)
    expect(screen.queryByRole('status', { name: /Savings rate/ })).not.toBeInTheDocument()
    await user.type(spending, '30000')
    expect(screen.getByRole('status', { name: 'Savings rate: -20.0%' })).toBeInTheDocument()

    await user.clear(income)
    await user.type(income, '0')
    expect(screen.getByRole('status', { name: 'Savings rate: unavailable' })).toHaveTextContent('—')

    await user.clear(spending)
    await user.type(spending, '0')
    await user.clear(income)
    await user.type(income, '25000')
    expect(screen.getByRole('status', { name: 'Savings rate: 100.0%' })).toBeInTheDocument()
  })

  it('uses reporting-currency assets for cash coverage and matches the review after edits', async () => {
    const user = userEvent.setup()
    render(
      <CsvOnboardingFlow
        initialSource="manual"
        initialStep="financial-picture"
        prefill={{
          reportingCurrency: 'HKD',
          averageMonthlyIncome: '25000',
          averageMonthlyExpenses: '14000',
          accounts: [
            {
              name: 'Cash',
              accountType: 'asset',
              currencyCode: 'HKD',
              cardNetwork: 'generic',
              openingBalance: 84000,
            },
            {
              name: 'USD cash',
              accountType: 'asset',
              currencyCode: 'USD',
              cardNetwork: 'generic',
              openingBalance: 10000,
            },
            {
              name: 'Visa',
              accountType: 'credit_card',
              currencyCode: 'HKD',
              cardNetwork: 'visa',
              openingBalance: -12000,
            },
          ],
        }}
      />
    )
    expect(screen.getByRole('status', { name: 'Cash coverage: 6.0 months' })).toHaveTextContent(
      '6.0 months'
    )
    const cashFlowStep = screen.getByRole('button', { name: /Go to step \d+: Cash flow/ })
    await user.hover(cashFlowStep)
    expect(cashFlowStep).toHaveAccessibleDescription(
      /Savings rate.*44\.0%.*Cash coverage.*6\.0 months/
    )
    const spending = screen.getByLabelText('Average monthly spending')
    await user.clear(spending)
    expect(screen.queryByRole('status', { name: /Cash coverage/ })).not.toBeInTheDocument()
    await user.hover(cashFlowStep)
    expect(cashFlowStep).toHaveAccessibleDescription(/Savings rate.*—.*Cash coverage.*—/)
    await user.type(spending, '21000')
    expect(screen.getByRole('status', { name: 'Cash coverage: 4.0 months' })).toHaveTextContent(
      '4.0 months'
    )
    await user.hover(cashFlowStep)
    expect(cashFlowStep).toHaveAccessibleDescription(
      /Savings rate.*16\.0%.*Cash coverage.*4\.0 months/
    )

    await user.click(screen.getByRole('button', { name: /Go to step \d+: Review/ }))
    await waitFor(() =>
      expect(screen.getByText('Cash coverage').nextElementSibling).toHaveTextContent('4.0 months')
    )
    await user.click(screen.getByRole('button', { name: /Go to step \d+: Cash flow/ }))
    const restoredSpending = await screen.findByLabelText('Average monthly spending')
    await user.clear(restoredSpending)
    await user.type(restoredSpending, '0')
    expect(screen.getByRole('status', { name: 'Cash coverage: unavailable' })).toHaveTextContent(
      '—'
    )
    cashFlowStep.focus()
    await waitFor(() =>
      expect(cashFlowStep).toHaveAccessibleDescription(/Savings rate.*100\.0%.*Cash coverage.*—/)
    )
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
