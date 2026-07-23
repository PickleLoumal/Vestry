import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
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

  it('keeps unsaved preferences visible when Electron persistence fails', async () => {
    setTelemetryPreferences.mockRejectedValueOnce(new Error('IPC unavailable'))
    render(<PrivacyDiagnosticsPage />)

    await userEvent.click(screen.getByRole('switch', { name: 'Send crash reports' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Could not save privacy preferences',
        expect.objectContaining({ description: 'IPC unavailable' })
      )
    })
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeEnabled()
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('marks preferences saved only after Electron persistence succeeds', async () => {
    setTelemetryPreferences.mockResolvedValueOnce(undefined)
    render(<PrivacyDiagnosticsPage />)

    await userEvent.click(screen.getByRole('switch', { name: 'Share product analytics' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Privacy preferences saved'))
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
  })

  it('describes local storage and provider-bound data separately', () => {
    render(<PrivacyDiagnosticsPage />)

    expect(screen.getByText(/ledger and uploaded files are stored on this Mac/i)).toBeVisible()
    expect(screen.getAllByText(/selected financial context/i)).toHaveLength(2)
    expect(screen.getByText(/PostHog EU/i)).toBeVisible()
    expect(screen.getByText(/Sentry DE/i)).toBeVisible()
    expect(screen.getAllByText('Region / retention')).toHaveLength(4)
    expect(screen.getAllByText('Deletion')).toHaveLength(4)
    expect(screen.queryByText(/Financial data remains on this device/i)).not.toBeInTheDocument()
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
    render(<PrivacyDiagnosticsPage />)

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
      description: 'Vestry-backup.vestrybackup',
    })
  })
})
