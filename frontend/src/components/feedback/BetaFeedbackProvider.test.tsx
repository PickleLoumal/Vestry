import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const setTelemetryPreferences = vi.hoisted(() => vi.fn())
const pruneExpiredBetaFeedbackQueue = vi.hoisted(() => vi.fn(async () => undefined))
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))
const authState = vi.hoisted(() => ({ status: 'unauthed' }))

vi.mock('@/lib/telemetry', () => ({
  captureTelemetryEvent: vi.fn(),
  DEFAULT_TELEMETRY_CHOICES: { productAnalytics: true, crashReports: true, includeDiagnosticsByDefault: false },
  getTelemetryPreferences: () => ({
    productAnalytics: false,
    crashReports: false,
    includeDiagnosticsByDefault: false,
  }),
  hasTelemetryConsent: () => false,
  setTelemetryPreferences,
}))
vi.mock('@/lib/betaFeedback', () => ({
  flushBetaFeedbackQueue: vi.fn(async () => undefined),
  pruneExpiredBetaFeedbackQueue,
  previewFeedbackDiagnostics: vi.fn(async () => ({})),
  submitBetaFeedback: vi.fn(),
}))
vi.mock('@/shared/api/runtime', () => ({ isLocalAppMode: () => true }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => authState,
}))
vi.mock('sonner', () => ({ toast }))

import { BetaFeedbackProvider } from './BetaFeedbackProvider'

describe('BetaFeedbackProvider privacy notice', () => {
  beforeEach(() => {
    setTelemetryPreferences.mockReset()
    toast.error.mockReset()
    toast.success.mockReset()
    pruneExpiredBetaFeedbackQueue.mockClear()
    authState.status = 'unauthed'
  })

  it('prunes expired local feedback on startup without requiring authentication', async () => {
    render(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    await waitFor(() => expect(pruneExpiredBetaFeedbackQueue).toHaveBeenCalledOnce())
  })

  it('waits until the user is authenticated before showing privacy consent', async () => {
    const view = render(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    expect(
      screen.queryByRole('heading', { name: 'Privacy and diagnostics' })
    ).not.toBeInTheDocument()

    authState.status = 'authed'
    view.rerender(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    expect(await screen.findByRole('heading', { name: 'Privacy and diagnostics' })).toBeVisible()
    expect(screen.getByRole('switch', { name: 'Share product analytics' })).toBeChecked()
    expect(screen.getByRole('switch', { name: 'Send crash reports' })).toBeChecked()
    expect(screen.getByText(/sends the prompt and context needed for that request/i)).toBeVisible()
    expect(
      screen.queryByText(/Optional pseudonymous analytics are processed/)
    ).not.toBeInTheDocument()

    authState.status = 'expired'
    view.rerender(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    expect(
      screen.queryByRole('heading', { name: 'Privacy and diagnostics' })
    ).not.toBeInTheDocument()
  })

  it('persists the selected defaults and allows either purpose to be disabled', async () => {
    authState.status = 'authed'
    setTelemetryPreferences.mockResolvedValueOnce(undefined)
    render(<BetaFeedbackProvider><div>App content</div></BetaFeedbackProvider>)
    expect(setTelemetryPreferences).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('switch', { name: 'Send crash reports' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() => expect(setTelemetryPreferences).toHaveBeenCalledWith({
      productAnalytics: true, crashReports: false, includeDiagnosticsByDefault: false,
    }))
  })

  it('does not dismiss consent until Electron persistence succeeds', async () => {
    authState.status = 'authed'
    setTelemetryPreferences.mockRejectedValueOnce(new Error('IPC unavailable'))
    render(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Could not save privacy preferences',
        expect.objectContaining({ description: 'IPC unavailable' })
      )
    })
    expect(screen.getByRole('heading', { name: 'Privacy and diagnostics' })).toBeVisible()
  })
})
