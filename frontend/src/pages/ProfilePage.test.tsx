import { toastIcons } from '@/components/ui/toast-icons'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ProfilePage } from './ProfilePage'

const authMocks = vi.hoisted(() => ({
  updateProfile: vi.fn(),
  uploadAvatar: vi.fn(),
}))

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
}))

const apiMocks = vi.hoisted(() => ({
  useListLedgersLedgersGet: vi.fn(),
  useListAccountsAccountsGet: vi.fn(),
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
  toast: { success: toastMocks.success },
}))

vi.mock('@/shared/api', () => ({
  useListLedgersLedgersGet: apiMocks.useListLedgersLedgersGet,
  useListAccountsAccountsGet: apiMocks.useListAccountsAccountsGet,
  useUpdateLedgerLedgersLedgerIdPatch: () => ({
    mutateAsync: apiMocks.mutateAsync,
  }),
}))

function renderProfilePage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <ProfilePage />
    </QueryClientProvider>
  )
}

describe('ProfilePage', () => {
  beforeEach(() => {
    authMocks.updateProfile.mockReset().mockResolvedValue(undefined)
    authMocks.uploadAvatar.mockReset()
    toastMocks.success.mockReset()
    apiMocks.useListLedgersLedgersGet.mockReset()
    apiMocks.useListAccountsAccountsGet.mockReset()
    apiMocks.mutateAsync.mockReset()
    apiMocks.useListAccountsAccountsGet.mockReturnValue({ data: { data: [] } })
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
    apiMocks.useListAccountsAccountsGet.mockReturnValue({
      data: {
        data: [{ currency_code: 'HKD' }, { currency_code: 'CNY' }],
      },
    })

    renderProfilePage()

    const currencyPicker = screen.getByRole('combobox', { name: 'Reporting currency' })
    expect(currencyPicker).toHaveTextContent('HKD')
    await userEvent.click(screen.getByRole('combobox'))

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

    renderProfilePage()

    await userEvent.click(screen.getByRole('combobox'))
    await userEvent.click(screen.getByRole('button', { name: 'USD' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => {
      expect(apiMocks.mutateAsync).toHaveBeenCalledWith({
        ledgerId: 'ledger-1',
        data: { reporting_currency: 'USD' },
      })
    })

    await waitFor(() => {
      expect(toastMocks.success).toHaveBeenCalledWith('Financial preferences updated', {
        icon: toastIcons.save,
      })
      expect(screen.getByRole('button', { name: 'Save changes' })).not.toBeDisabled()
    })
    finishRefresh()

    const invalidatedKeys = [...invalidateSpy.mock.calls, ...resetSpy.mock.calls].map(
      ([arg]) => (arg as { queryKey?: unknown[] } | undefined)?.queryKey
    )
    expect(invalidatedKeys).toContainEqual(['/ledgers'])
    expect(invalidatedKeys).toContainEqual(['transactions'])
    expect(invalidatedKeys).toContainEqual(['quant'])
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

    renderProfilePage()

    await userEvent.click(screen.getByRole('button', { name: 'Timezone' }))

    expect(screen.getByRole('dialog')).toBeInTheDocument()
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

  it('saves profile changes from the shared page footer', async () => {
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

    renderProfilePage()

    const saveButton = screen.getByRole('button', { name: 'Save changes' })
    expect(saveButton).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save profile' })).not.toBeInTheDocument()

    const displayNameInput = screen.getByLabelText('Display name')
    await userEvent.clear(displayNameInput)
    await userEvent.type(displayNameInput, 'Updated Name')
    expect(saveButton).toBeEnabled()

    await userEvent.click(saveButton)

    await waitFor(() => {
      expect(authMocks.updateProfile).toHaveBeenCalledWith({
        username: 'homemini',
        displayName: 'Updated Name',
        avatarUrl: null,
        timezone: 'Asia/Hong_Kong',
      })
    })
    expect(toastMocks.success).toHaveBeenCalledWith('Profile updated', { icon: toastIcons.edit })
    expect(screen.queryByText('Profile updated.')).not.toBeInTheDocument()
  })
})
