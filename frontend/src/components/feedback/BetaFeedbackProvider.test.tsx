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
    productAnalytics: false,
    crashReports: false,
  },
  getTelemetryPreferences: () => ({
    productAnalytics: false,
    crashReports: false,
  }),
  hasTelemetryConsent: () => authState.consent,
  setTelemetryPreferences,
}))
vi.mock('@/lib/betaFeedback', () => ({
  startBetaFeedbackQueue,
  submitBetaFeedback: vi.fn(),
  buildFeedbackDiagnostics: vi.fn(async () => ({ schema_version: 1, app_version: 'test-release' })),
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
    authState.me = { id: 'user-a' }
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
    expect(screen.getByText('Your feedback can be used to improve Leviathanvestry')).toBeVisible()
    expect(screen.queryByRole('switch', { name: 'May we contact you?' })).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: /Include technical diagnostics/ })).not.toBeChecked()
    await userEvent.type(screen.getByLabelText('Details'), 'The tool failed')
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('Feedback sent', expect.anything())
    )
    expect(submitBetaFeedback).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'The tool failed',
        ownerId: 'user-a',
        diagnostics: null,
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

  it('allows changing the type of feedback opened from a down vote', async () => {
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
    const context = { sessionId: 'session-1', interactionId: 'run-1', messageId: '42' }
    act(() =>
      window.dispatchEvent(
        new CustomEvent('vestry:open-feedback', {
          detail: { source: 'thumbs_down', context },
        })
      )
    )

    const trigger = screen.getByRole('combobox', { name: 'Feedback type' })
    expect(trigger).toBeEnabled()
    expect(trigger).toHaveTextContent('AI response')
    await userEvent.click(screen.getByRole('button', { name: 'Incorrect' }))
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('button', { name: 'Bug' }))
    expect(trigger).toHaveTextContent('Bug')
    expect(screen.queryByText('What went wrong?')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: /Include technical diagnostics/ }))
    await userEvent.click(await screen.findByText('Review diagnostic details'))
    expect(screen.getByText(/test-release/)).toBeVisible()
    await userEvent.type(screen.getByLabelText('Details'), 'The feedback selector did not open')
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    await waitFor(() =>
      expect(submitBetaFeedback).toHaveBeenCalledWith(
        expect.objectContaining({
          category: 'bug',
          source: 'thumbs_down',
          context,
          reasons: undefined,
          diagnostics: { schema_version: 1, app_version: 'test-release' },
        })
      )
    )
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

  it('closes the previous account draft and ignores its late receipt', async () => {
    authState.status = 'authed'
    authState.consent = true
    let finish!: (receipt: Awaited<ReturnType<typeof submitBetaFeedback>>) => void
    vi.mocked(submitBetaFeedback).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const provider = () => <BetaFeedbackProvider>App</BetaFeedbackProvider>
    const view = render(provider())
    act(() => window.dispatchEvent(new CustomEvent('vestry:open-feedback')))
    await userEvent.type(screen.getByLabelText('Details'), 'Account A private draft')
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    authState.me = { id: 'user-b' }
    view.rerender(provider())
    expect(screen.queryByLabelText('Details')).not.toBeInTheDocument()
    act(() => window.dispatchEvent(new CustomEvent('vestry:open-feedback')))
    expect(screen.getByLabelText('Details')).toHaveValue('')
    await act(async () => finish({ id: 'a', shortId: 'A', state: 'received', createdAt: new Date().toISOString() }))
    expect(screen.getByLabelText('Details')).toBeVisible()
    expect(toast.success).not.toHaveBeenCalled()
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
    expect(screen.getByRole('switch', { name: 'Share product analytics' })).not.toBeChecked()
    expect(screen.getByRole('switch', { name: 'Send crash reports' })).not.toBeChecked()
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
        productAnalytics: false,
        crashReports: true,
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
