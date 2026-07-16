import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const setTelemetryPreferences = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))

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
})
