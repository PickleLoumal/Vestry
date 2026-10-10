import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const setTelemetryPreferences = vi.hoisted(() => vi.fn())
const stopQueue = vi.hoisted(() => vi.fn())
const startBetaFeedbackQueue = vi.hoisted(() => vi.fn(() => stopQueue))
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))
const authState = vi.hoisted(() => ({ status: 'unauthed', me: { id: 'user-a' }, consent: false }))

vi.mock('@/lib/telemetry', () => ({
  captureTelemetryEvent: vi.fn(),
  DEFAULT_TELEMETRY_CHOICES: {
    productAnalytics: true,
    crashReports: true,
    includeDiagnosticsByDefault: false,
  },
  getTelemetryPreferences: () => ({
    productAnalytics: false,
    crashReports: false,
    includeDiagnosticsByDefault: false,
  }),
  hasTelemetryConsent: () => authState.consent,
  setTelemetryPreferences,
}))
vi.mock('@/lib/betaFeedback', () => ({
  startBetaFeedbackQueue,
  previewFeedbackDiagnostics: vi.fn(async () => ({})),
  submitBetaFeedback: vi.fn(),
}))
vi.mock('@/shared/api/runtime', () => ({ isLocalAppMode: () => true }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => authState,
}))
vi.mock('sonner', () => ({ toast }))

import { submitBetaFeedback } from '@/lib/betaFeedback'
import { BetaFeedbackProvider } from './BetaFeedbackProvider'

describe('BetaFeedbackProvider privacy notice', () => {
  beforeEach(() => {
    setTelemetryPreferences.mockReset()
    toast.error.mockReset()
    toast.success.mockReset()
    startBetaFeedbackQueue.mockClear()
    stopQueue.mockClear()
    authState.status = 'unauthed'
    authState.consent = false
  })

  it('submits the simplified Sentry form without a contact option', async () => {
    authState.status = 'authed'
    authState.consent = true
    vi.mocked(submitBetaFeedback).mockResolvedValueOnce({
      id: 'event-id',
      shortId: 'EVENT-ID',
      state: 'received',
      createdAt: new Date().toISOString(),
    })
    render(
      <BetaFeedbackProvider>
        <div>App</div>
      </BetaFeedbackProvider>
    )
    act(() => window.dispatchEvent(new CustomEvent('vestry:open-feedback')))
    expect(screen.getByText(/Feedback is sent directly to Sentry/)).toBeVisible()
    expect(screen.queryByRole('switch', { name: 'May we contact you?' })).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Details'), 'The tool failed')
    await userEvent.click(screen.getByRole('button', { name: 'Send feedback' }))
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('Feedback sent', expect.anything())
    )
    expect(submitBetaFeedback).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'The tool failed',
        ownerId: 'user-a',
        includeDiagnostics: false,
      })
    )
    expect(vi.mocked(submitBetaFeedback).mock.calls.at(-1)?.[0]).not.toHaveProperty('allowContact')
  })

  it('starts expiry scheduling without requiring authentication', async () => {
    render(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    expect(startBetaFeedbackQueue).toHaveBeenCalledWith(undefined)
  })

  it('disposes the old scheduler on account changes and unmount', () => {
    authState.status = 'authed'
    authState.consent = true
    const view = render(
      <BetaFeedbackProvider>
        <div>App</div>
      </BetaFeedbackProvider>
    )
    expect(startBetaFeedbackQueue).toHaveBeenLastCalledWith('user-a')
    authState.status = 'unauthed'
    view.rerender(
      <BetaFeedbackProvider>
        <div>App</div>
      </BetaFeedbackProvider>
    )
    expect(stopQueue).toHaveBeenCalledOnce()
    expect(startBetaFeedbackQueue).toHaveBeenLastCalledWith(undefined)
    view.unmount()
    expect(stopQueue).toHaveBeenCalledTimes(2)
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
    render(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )
    expect(setTelemetryPreferences).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('switch', { name: 'Send crash reports' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(setTelemetryPreferences).toHaveBeenCalledWith({
        productAnalytics: true,
        crashReports: false,
        includeDiagnosticsByDefault: false,
      })
    )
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
