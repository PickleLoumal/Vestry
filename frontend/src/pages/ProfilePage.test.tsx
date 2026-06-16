import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ProfilePage } from './ProfilePage'

const authMocks = vi.hoisted(() => ({
  updateProfile: vi.fn(),
  uploadAvatar: vi.fn(),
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
    },
    updateProfile: authMocks.updateProfile,
    uploadAvatar: authMocks.uploadAvatar,
  }),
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

    await userEvent.click(screen.getByRole('combobox'))

    expect(screen.getByText('Your currency')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'HKD' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'CNY' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'USD' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'EUR' })).toBeInTheDocument()
  })

  it('invalidates ledger-derived queries after saving reporting currency', async () => {
    const invalidateSpy = vi
      .spyOn(QueryClient.prototype, 'invalidateQueries')
      .mockResolvedValue(undefined)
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
    await userEvent.click(screen.getByRole('option', { name: 'USD' }))
    await userEvent.click(screen.getByRole('button', { name: /save financial preferences/i }))

    await waitFor(() => {
      expect(apiMocks.mutateAsync).toHaveBeenCalledWith({
        ledgerId: 'ledger-1',
        data: { reporting_currency: 'USD' },
      })
    })

    const invalidatedKeys = invalidateSpy.mock.calls.map(
      ([arg]) => (arg as { queryKey?: unknown[] } | undefined)?.queryKey
    )
    expect(invalidatedKeys).toContainEqual(['/ledgers'])
    expect(invalidatedKeys).toContainEqual(['transactions'])
    expect(invalidatedKeys).toContainEqual(['quant'])
    expect(invalidatedKeys).toContainEqual(['/budgets/plan'])
    expect(invalidatedKeys).toContainEqual(['/budgets/comparison'])
    expect(invalidatedKeys).toContainEqual(['piggy-banks'])

    invalidateSpy.mockRestore()
  })
})
