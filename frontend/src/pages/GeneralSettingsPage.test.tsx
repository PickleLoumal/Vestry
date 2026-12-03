import { AppearanceSettingsPage } from './AppearanceSettingsPage'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ICON_STYLE_STORAGE_KEY } from '@/components/icons/iconStylePreference'
import { GeneralSettingsPage } from './GeneralSettingsPage'

const authMocks = vi.hoisted(() => ({
  updateProfile: vi.fn(),
  uploadAvatar: vi.fn(),
}))

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
}))

const apiMocks = vi.hoisted(() => ({
  useListLedgersLedgersGet: vi.fn(),
  useAccountIdentities: vi.fn(),
  mutateAsync: vi.fn(),
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      username: 'homemini',
      displayName: 'Home Mini',
      avatarUrl: '',
      timezone: 'Asia/Hong_Kong',
    },
    updateProfile: authMocks.updateProfile,
    uploadAvatar: authMocks.uploadAvatar,
  }),
}))

vi.mock('sonner', () => ({
  toast: toastMocks,
}))

vi.mock('next-themes', () => ({ useTheme: () => ({ theme: 'system', setTheme: vi.fn() }) }))
vi.mock('@/shared/api/accountIdentities', () => ({ useAccountIdentities: apiMocks.useAccountIdentities }))
vi.mock('@/shared/api', () => ({
  useListLedgersLedgersGet: apiMocks.useListLedgersLedgersGet,
  useUpdateLedgerLedgersLedgerIdPatch: () => ({
    mutateAsync: apiMocks.mutateAsync,
  }),
}))

function renderGeneralPage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <GeneralSettingsPage />
    </QueryClientProvider>
  )
}

describe('GeneralSettingsPage', () => {
  beforeEach(() => {
    localStorage.removeItem(ICON_STYLE_STORAGE_KEY)
    authMocks.updateProfile.mockReset().mockResolvedValue(undefined)
    authMocks.uploadAvatar.mockReset()
    toastMocks.success.mockReset()
    apiMocks.useListLedgersLedgersGet.mockReset()
    apiMocks.useAccountIdentities.mockReset()
    apiMocks.mutateAsync.mockReset()
    apiMocks.useAccountIdentities.mockReturnValue({ data: { data: [] } })
  })

  it('persists the icon style selected from Appearance settings', async () => {
    apiMocks.useListLedgersLedgersGet.mockReturnValue({ data: { items: [] } })
    render(<AppearanceSettingsPage />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('combobox', { name: 'Icon style' }))
    await user.click(screen.getByRole('button', { name: 'Classic', exact: true }))
    expect(localStorage.getItem(ICON_STYLE_STORAGE_KEY)).toBe('classic')
    await user.click(screen.getByRole('combobox', { name: 'Icon style' }))
    await user.click(screen.getByRole('button', { name: 'Vestry', exact: true }))
    expect(localStorage.getItem(ICON_STYLE_STORAGE_KEY)).toBe('vestry')
  })

  it('shows the full ISO catalog when reporting currency is already HKD', async () => {
    apiMocks.useListLedgersLedgersGet.mockReturnValue({
      data: {
        items: [
          {
            id: 'ledger-1',
            name: 'Primary',
            reporting_currency: 'HKD',
            created_at: '2026-05-14T00:00:00Z',
          },
        ],
      },
    })
    apiMocks.useAccountIdentities.mockReturnValue({
      data: {
        data: [
          { type: 'credit_card', currency_code: 'EUR' },
          { type: 'asset', currency_code: 'HKD' },
          { type: 'asset', currency_code: 'CNY' },
          { type: 'liability', currency_code: 'GBP' },
          { type: 'income', currency_code: 'CHF' },
        ],
      },
    })

    renderGeneralPage()

    const currencyPicker = screen.getByRole('combobox', { name: 'Reporting currency' })
    expect(currencyPicker).toHaveTextContent('HKD')
    await userEvent.click(screen.getByRole('combobox', { name: 'Reporting currency' }))

    expect(screen.queryByText('Your currency')).not.toBeInTheDocument()
    const hkdOption = screen.getByRole('button', { name: 'HKD' })
    expect(hkdOption).toBeInTheDocument()
    expect(hkdOption.querySelector('[data-currency-flag-variant="small"] img')).toHaveAttribute(
      'src',
      'https://flagcdn.com/w80/hk.png'
    )
    expect(screen.getByRole('button', { name: 'CNY' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'USD' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'EUR' })).toBeInTheDocument()
    expect([...document.querySelectorAll('[data-currency-option]')].slice(0, 4).map((option) => option.getAttribute('aria-label'))).toEqual(['HKD', 'CNY', 'EUR', 'GBP'])
  })

  it('finishes saving before reports refresh and invalidates each family once', async () => {
    let finishRefresh!: () => void
    const refresh = new Promise<void>((resolve) => {
      finishRefresh = resolve
    })
    const invalidateSpy = vi
      .spyOn(QueryClient.prototype, 'invalidateQueries')
      .mockReturnValue(refresh)
    const resetSpy = vi.spyOn(QueryClient.prototype, 'resetQueries').mockReturnValue(refresh)
    apiMocks.useListLedgersLedgersGet.mockReturnValue({
      data: {
        items: [
          {
            id: 'ledger-1',
            name: 'Primary',
            reporting_currency: 'HKD',
            created_at: '2026-05-14T00:00:00Z',
          },
        ],
      },
    })
    apiMocks.mutateAsync.mockResolvedValue({
      id: 'ledger-1',
      name: 'Primary',
      reporting_currency: 'USD',
      created_at: '2026-05-14T00:00:00Z',
    })

    renderGeneralPage()

    await userEvent.click(screen.getByRole('combobox', { name: 'Reporting currency' }))
    await userEvent.click(screen.getByRole('button', { name: 'USD' }))

    await waitFor(() => {
      expect(apiMocks.mutateAsync).toHaveBeenCalledWith({
        ledgerId: 'ledger-1',
        data: { reporting_currency: 'USD' },
      })
    })

    await waitFor(() => {
      expect(screen.getByRole('combobox', { name: 'Reporting currency' })).toBeEnabled()
    })
    finishRefresh()

    const invalidatedKeys = [...invalidateSpy.mock.calls, ...resetSpy.mock.calls].map(
      ([arg]) => (arg as { queryKey?: unknown[] } | undefined)?.queryKey
    )
    expect(invalidatedKeys).toContainEqual(['/ledgers'])
    expect(invalidatedKeys).toContainEqual(['transactions'])
    expect(invalidatedKeys).toContainEqual(['financial'])
    expect(
      invalidatedKeys.filter((key) => JSON.stringify(key) === JSON.stringify(['goals']))
    ).toHaveLength(1)
    expect(invalidatedKeys).toContainEqual(['/budgets/plan'])
    expect(invalidatedKeys).toContainEqual(['/budgets/comparison'])
    expect(invalidatedKeys).toContainEqual(['goals'])

    invalidateSpy.mockRestore()
    resetSpy.mockRestore()
  })

  it('opens the map timezone selector from the profile field', async () => {
    apiMocks.useListLedgersLedgersGet.mockReturnValue({ data: { items: [] } })

    renderGeneralPage()

    await userEvent.click(screen.getByRole('button', { name: 'Timezone' }))

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('Select a new time zone')).toBeInTheDocument()
    expect(screen.getByText(/select its time zone on the world map/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Closest city' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveClass('bg-background', 'h-7')
    expect(screen.getByRole('button', { name: 'Use time zone' })).toHaveClass('bg-primary')

    await userEvent.click(screen.getByRole('button', { name: 'Closest city' }))
    const search = screen.getByRole('textbox', { name: 'Search time zones' })
    expect(search).toHaveFocus()
    await userEvent.type(search, 'Tokyo')
    expect(screen.getByRole('button', { name: /Japan \/ Tokyo.*UTC\+09:00/i })).toBeInTheDocument()
  })
})

it('switches global typography and retains weight when switching back to Inter', async () => {
  apiMocks.useListLedgersLedgersGet.mockReturnValue({ data: { items: [] } })
  apiMocks.useAccountIdentities.mockReturnValue({ data: { data: [] } })
  render(<AppearanceSettingsPage />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('combobox', { name: 'Font', exact: true }))
  await user.click(screen.getByRole('button', { name: 'SF Pro Rounded', exact: true }))
  expect(document.documentElement.dataset.font).toBe('rounded')
  await user.click(screen.getByRole('combobox', { name: 'Font weight', exact: true }))
  await user.click(screen.getByRole('button', { name: 'Slightly heavier', exact: true }))
  expect(document.documentElement.style.getPropertyValue('--vestry-font-weight-offset')).toBe('15')
  await user.click(screen.getByRole('combobox', { name: 'Font', exact: true }))
  await user.click(screen.getByRole('button', { name: 'Inter (Default)', exact: true }))
  expect(JSON.parse(localStorage.getItem('vestry-typography')!)).toEqual({ font: 'inter', weight: '15' })
  await user.click(screen.getByRole('combobox', { name: 'Font weight', exact: true }))
  await user.click(screen.getByRole('button', { name: 'Default', exact: true }))
})

it('keeps appearance controls out of General', () => {
  apiMocks.useListLedgersLedgersGet.mockReturnValue({ data: { items: [] } })
  apiMocks.useAccountIdentities.mockReturnValue({ data: { data: [] } })
  renderGeneralPage()
  for (const name of ['Appearance', 'Icon style', 'Font', 'Font weight']) {
    expect(screen.queryByRole('combobox', { name, exact: true })).not.toBeInTheDocument()
  }
})
