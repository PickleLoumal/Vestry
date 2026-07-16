import { userClient } from '@/lib/userClient'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { onboardingApi } from './api'

vi.mock('@/lib/userClient', () => ({
  userClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
  },
}))

const stateWire = {
  status: 'in_progress',
  current_step: 'accounts',
  session_id: 'onboarding-session-1',
  steps: [
    {
      step: 'profile_goals',
      status: 'confirmed',
      draft: { preferences: { language: 'English' }, goals: [] },
      version: 2,
      confirmed_entity_ids: ['goal-1'],
    },
    {
      step: 'accounts',
      status: 'draft',
      draft: { reporting_currency: 'HKD', accounts: [] },
      version: 4,
      confirmed_entity_ids: [],
    },
  ],
  created_at: '2026-07-11T01:00:00Z',
  updated_at: '2026-07-11T02:00:00Z',
  completed_at: null,
  locale: 'en',
  welcome_completed: true,
  profile_focus: 'about_me',
  section_completion: {
    about_me: 0,
    style: 0.75,
    goals: 0,
    accounts: 0,
    categories: 0,
    budget: 0,
  },
  form_progress: {
    current_field: 'accounts.cash.0.balance',
    completed: 13,
    total: 26,
    current_step_index: 2,
    fields: [
      { key: 'accounts.cash.0.name', step: 'accounts', status: 'completed' },
      { key: 'accounts.cash.0.balance', step: 'accounts', status: 'current' },
    ],
  },
}

describe('onboardingApi', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('normalizes state while preserving the full draft payload', async () => {
    vi.mocked(userClient.get).mockResolvedValue(stateWire)

    const state = await onboardingApi.getState()

    expect(userClient.get).toHaveBeenCalledWith('/onboarding/state')
    expect(state).toMatchObject({
      status: 'in_progress',
      currentStep: 'accounts',
      sessionId: 'onboarding-session-1',
      completedAt: null,
    })
    expect(state.steps[0]).toEqual({
      step: 'profile_goals',
      status: 'confirmed',
      version: 2,
      confirmedEntityIds: ['goal-1'],
      draft: { preferences: { language: 'English' }, goals: [] },
    })
    expect(state.formProgress).toEqual({
      currentField: 'accounts.cash.0.balance',
      completed: 13,
      total: 26,
      currentStepIndex: 2,
      fields: [
        { key: 'accounts.cash.0.name', step: 'accounts', status: 'completed' },
        { key: 'accounts.cash.0.balance', step: 'accounts', status: 'current' },
      ],
    })
  })

  it('saves the complete draft with optimistic versioning', async () => {
    vi.mocked(userClient.put).mockResolvedValue(stateWire)
    const draft = {
      reporting_currency: 'HKD',
      accounts: [{ draft_id: 'account-1', name: 'Main account', opening_balance: 12_000 }],
      future_server_field: { keep: true },
    }

    const state = await onboardingApi.saveDraft('accounts', draft, 4)

    expect(userClient.put).toHaveBeenCalledWith('/onboarding/stages/accounts/draft', {
      draft,
      expected_version: 4,
    })
    expect(state.currentStep).toBe('accounts')
  })

  it('starts onboarding through its idempotent endpoint', async () => {
    vi.mocked(userClient.post).mockResolvedValue(stateWire)

    const state = await onboardingApi.start()

    expect(userClient.post).toHaveBeenCalledWith('/onboarding/start')
    expect(state.sessionId).toBe('onboarding-session-1')
  })

  it('normalizes older state payloads safely during a rolling backend restart', async () => {
    const {
      locale: _locale,
      welcome_completed: _welcomeCompleted,
      profile_focus: _profileFocus,
      section_completion: _sectionCompletion,
      form_progress: _formProgress,
      ...olderState
    } = stateWire
    vi.mocked(userClient.get).mockResolvedValue(olderState)

    const state = await onboardingApi.getState()

    expect(state).toMatchObject({
      locale: null,
      welcomeCompleted: false,
      profileFocus: 'about_me',
      sectionCompletion: {
        about_me: 0,
        style: 0,
        goals: 0,
        accounts: 0,
        categories: 0,
        budget: 0,
      },
      formProgress: null,
    })
  })

  it('saves the welcome locale and normalizes resumable presentation state', async () => {
    vi.mocked(userClient.put).mockResolvedValue({
      ...stateWire,
      locale: 'zh-Hant',
      welcome_completed: true,
      profile_focus: 'about_me',
    })

    const state = await onboardingApi.saveWelcome('zh-Hant')

    expect(userClient.put).toHaveBeenCalledWith('/onboarding/welcome', {
      locale: 'zh-Hant',
    })
    expect(state).toMatchObject({
      locale: 'zh-Hant',
      welcomeCompleted: true,
      profileFocus: 'about_me',
    })
  })

  it('confirms a stage against the draft version and normalizes the result', async () => {
    vi.mocked(userClient.post).mockResolvedValue({
      state: { ...stateWire, current_step: 'categories' },
      confirmed_step: 'accounts',
      created_entity_ids: ['account-1'],
      idempotent_retry: false,
    })

    const result = await onboardingApi.confirm('accounts', 4)

    expect(userClient.post).toHaveBeenCalledWith('/onboarding/stages/accounts/confirm', {
      expected_version: 4,
    })
    expect(result).toMatchObject({
      confirmedStep: 'accounts',
      createdEntityIds: ['account-1'],
      idempotentRetry: false,
      state: { currentStep: 'categories' },
    })
  })
})
