import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const setTelemetryPreferences = vi.hoisted(() => vi.fn())
const pruneExpiredBetaFeedbackQueue = vi.hoisted(() => vi.fn(async () => undefined))
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))

vi.mock('@/lib/telemetry', () => ({
  captureTelemetryEvent: vi.fn(),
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
  useUserAuth: () => ({ status: 'unauthed' }),
}))
vi.mock('sonner', () => ({ toast }))

import { BetaFeedbackProvider } from './BetaFeedbackProvider'

describe('BetaFeedbackProvider privacy notice', () => {
  beforeEach(() => {
    setTelemetryPreferences.mockReset()
    toast.error.mockReset()
    toast.success.mockReset()
    pruneExpiredBetaFeedbackQueue.mockClear()
  })

  it('prunes expired local feedback on startup without requiring authentication', async () => {
    render(
      <BetaFeedbackProvider>
        <div>App content</div>
      </BetaFeedbackProvider>
    )

    await waitFor(() => expect(pruneExpiredBetaFeedbackQueue).toHaveBeenCalledOnce())
  })

  it('does not dismiss consent until Electron persistence succeeds', async () => {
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
