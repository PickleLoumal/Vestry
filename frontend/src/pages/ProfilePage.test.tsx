import { toastIcons } from '@/components/ui/toast-icons'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/components/settings/BookkeepingActivity', () => ({ BookkeepingActivity: () => null }))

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
      })
    })
    expect(toastMocks.success).toHaveBeenCalledWith('Profile updated', { icon: toastIcons.edit })
    expect(screen.queryByText('Profile updated.')).not.toBeInTheDocument()
  })
})
