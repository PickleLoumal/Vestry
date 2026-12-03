import { UserApiError, userClient } from '@/lib/userClient'
import { setApiFailureReporting } from '@/lib/apiFailureReporting'
import { captureTelemetryError } from '@/lib/telemetry'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { onboardingApi } from './api'

vi.mock('@/lib/userClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/userClient')>()),
  userClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}))
vi.mock('@/lib/telemetry', () => ({
  captureTelemetryError: vi.fn(),
  captureTelemetryEvent: vi.fn(),
}))

const wireState = {
  status: 'in_progress' as const,
  current_step: 'manual-account' as const,
  version: 3,
  draft: {
    source: 'manual' as const,
    accounts: [
      {
        name: 'Daily account',
        account_type: 'asset',
        currency_code: 'HKD',
        card_network: 'generic',
      },
    ],
  },
  created_at: '2026-09-03T00:00:00Z',
  updated_at: '2026-09-03T00:01:00Z',
  completed_at: null,
  completion_entity_ids_by_type: {},
  initial_health_snapshot: null,
}

describe('onboardingApi', () => {
  beforeEach(() => vi.clearAllMocks())

  it('normalizes the single recoverable draft', async () => {
    vi.mocked(userClient.get).mockResolvedValue(wireState)

    const state = await onboardingApi.getState()

    expect(state.currentStep).toBe('manual-account')
    expect(state.draft.accounts?.[0]).toMatchObject({
      accountType: 'asset',
      currencyCode: 'HKD',
    })
  })

  it('saves a whole draft with optimistic versioning', async () => {
    vi.mocked(userClient.put).mockResolvedValue(wireState)
    const draft = { source: 'manual', preferred_name: 'Ada' }

    await onboardingApi.saveDraft('manual-account', draft, 2)

    expect(userClient.put).toHaveBeenCalledWith('/onboarding/draft', {
      current_step: 'manual-account',
      draft,
      expected_version: 2,
    }, expect.objectContaining({ isExpectedError: expect.any(Function) }))
  })

  it('completes against the current draft version', async () => {
    vi.mocked(userClient.post).mockResolvedValue({
      state: { ...wireState, status: 'completed', current_step: null },
      entity_ids_by_type: { accounts: ['account-1'] },
      health_snapshot: { metrics: {}, source_legend: {} },
      idempotent_retry: false,
    })

    const result = await onboardingApi.complete(3)

    expect(userClient.post).toHaveBeenCalledWith('/onboarding/complete', {
      expected_version: 3,
    }, expect.objectContaining({ isExpectedError: expect.any(Function) }))
    expect(result.state.status).toBe('completed')
  })

  it('accepts the completed state returned with a stale draft conflict', async () => {
    const completedWireState = {
      ...wireState,
      status: 'completed' as const,
      current_step: null,
      completed_at: '2026-09-03T06:05:30Z',
      initial_health_snapshot: { metrics: {}, source_legend: {} },
    }
    vi.mocked(userClient.put).mockRejectedValue(
      new UserApiError(409, 'Onboarding changed before draft save', {
        detail: { code: 'draft_version_conflict', state: completedWireState },
      })
    )

    const result = await onboardingApi.saveDraft('manual-account', {}, 3)

    expect(result.status).toBe('completed')
    expect(userClient.get).not.toHaveBeenCalled()
  })

  it('reconciles an ambiguous completion failure with the canonical completed state', async () => {
    const completedWireState = {
      ...wireState,
      status: 'completed' as const,
      current_step: null,
      completed_at: '2026-09-03T06:05:30Z',
      completion_entity_ids_by_type: { accounts: ['account-1'] },
      initial_health_snapshot: { metrics: {}, source_legend: {} },
    }
    const transport = new TypeError('Failed to fetch')
    setApiFailureReporting(transport, 'reported')
    vi.mocked(userClient.post).mockRejectedValue(transport)
    vi.mocked(userClient.get).mockResolvedValue(completedWireState)

    const result = await onboardingApi.complete(3)

    expect(userClient.get).toHaveBeenCalledWith('/onboarding/state')
    expect(result.state.status).toBe('completed')
    expect(result.idempotentRetry).toBe(true)
  })

  it('reports a malformed success response at the feature boundary without treating it as a lost reply', async () => {
    vi.mocked(userClient.post).mockResolvedValue({ state: null })
    await expect(onboardingApi.complete(3)).rejects.toThrow()
    expect(captureTelemetryError).toHaveBeenCalledWith(expect.any(TypeError), 'onboarding_complete_failed')
    expect(userClient.get).not.toHaveBeenCalled()
  })
})
