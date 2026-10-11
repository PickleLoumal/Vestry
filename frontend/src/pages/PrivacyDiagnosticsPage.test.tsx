import { toastIcons } from '@/components/ui/toast-icons'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const setTelemetryPreferences = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))
const exportDataBackup = vi.hoisted(() => vi.fn())

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'user-a' } }),
}))
vi.mock('@/lib/betaFeedback', () => ({
  listQueuedFeedback: vi.fn(async () => []),
  requestBetaFeedback: vi.fn(),
}))
vi.mock('@/lib/telemetry', () => ({
  getTelemetryPreferences: () => ({
    productAnalytics: false,
    crashReports: false,
    includeDiagnosticsByDefault: false,
  }),
  resetInstallationId: vi.fn(),
  setTelemetryPreferences,
}))
vi.mock('sonner', () => ({ toast }))

import { PrivacyDiagnosticsPage } from './PrivacyDiagnosticsPage'

describe('PrivacyDiagnosticsPage', () => {
  beforeEach(() => {
    setTelemetryPreferences.mockReset()
    toast.error.mockReset()
    toast.success.mockReset()
    exportDataBackup.mockReset()
    window.vestryDesktop = undefined
  })

  it('retains the committed switch value when Electron persistence fails', async () => {
    setTelemetryPreferences.mockRejectedValueOnce(new Error('IPC unavailable'))
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
      >
        <MemoryRouter>
          <PrivacyDiagnosticsPage />
        </MemoryRouter>
      </QueryClientProvider>
    )

    await userEvent.click(screen.getByRole('switch', { name: 'Send crash reports' }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Could not save privacy preferences',
        expect.objectContaining({ description: 'IPC unavailable' })
      )
    })
    expect(screen.getByRole('switch', { name: 'Send crash reports' })).not.toBeChecked()
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('marks preferences saved only after Electron persistence succeeds', async () => {
    setTelemetryPreferences.mockResolvedValueOnce(undefined)
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
      >
        <MemoryRouter>
          <PrivacyDiagnosticsPage />
        </MemoryRouter>
      </QueryClientProvider>
    )

    await userEvent.click(screen.getByRole('switch', { name: 'Share product analytics' }))

    await waitFor(() =>
      expect(screen.getByRole('switch', { name: 'Share product analytics' })).toBeChecked()
    )
    expect(setTelemetryPreferences).toHaveBeenCalledWith({
      productAnalytics: true,
      crashReports: false,
      includeDiagnosticsByDefault: false,
    })
  })

  it('keeps provider processing inventories out of the diagnostics settings surface', () => {
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
      >
        <MemoryRouter>
          <PrivacyDiagnosticsPage />
        </MemoryRouter>
      </QueryClientProvider>
    )

    expect(screen.getByRole('heading', { name: 'Data controls' })).toBeVisible()
    expect(screen.getByRole('switch', { name: 'Share product analytics' })).toBeVisible()
    expect(screen.queryByText('When data leaves this device')).not.toBeInTheDocument()
    expect(screen.queryByText('Processing details')).not.toBeInTheDocument()
    expect(screen.queryByText('AI and embedding providers')).not.toBeInTheDocument()
  })

  it('exports a password-encrypted desktop backup', async () => {
    exportDataBackup.mockResolvedValueOnce({
      status: 'saved',
      filename: 'Vestry-backup.vestrybackup',
    })
    window.vestryDesktop = {
      exportDataBackup,
      restoreDataBackup: vi.fn(),
    } as never
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
      >
        <MemoryRouter>
          <PrivacyDiagnosticsPage />
        </MemoryRouter>
      </QueryClientProvider>
    )

    await userEvent.click(screen.getByRole('button', { name: 'Export backup' }))
    await userEvent.type(screen.getByLabelText('Passphrase'), 'correct horse battery staple')
    await userEvent.type(
      screen.getByLabelText('Confirm passphrase'),
      'correct horse battery staple'
    )
    await userEvent.click(screen.getByRole('button', { name: 'Choose location' }))

    await waitFor(() =>
      expect(exportDataBackup).toHaveBeenCalledWith('correct horse battery staple')
    )
    expect(toast.success).toHaveBeenCalledWith('Encrypted backup exported', {
      icon: toastIcons.download,
      description: 'Vestry-backup.vestrybackup',
    })
  })
})
