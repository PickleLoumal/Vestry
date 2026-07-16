import { act, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { OnboardingCompletion, buildOnboardingCompletionScenes } from './OnboardingCompletion'
import type { OnboardingState } from './types'

const completedState: OnboardingState = {
  status: 'completed',
  currentStep: null,
  sessionId: 'completed-onboarding-session',
  locale: 'zh-Hans',
  welcomeCompleted: true,
  profileFocus: 'profile_ready',
  sectionCompletion: {
    about_me: 1,
    style: 1,
    goals: 1,
    accounts: 1,
    categories: 1,
    budget: 1,
  },
  formProgress: {
    currentField: null,
    completed: 32,
    total: 32,
    currentStepIndex: null,
    fields: [],
  },
  steps: ['baseline', 'profile', 'accounts', 'categories', 'budget', 'review'].map((step) => ({
    step,
    status: 'confirmed',
    draft: {},
    version: 1,
    confirmedEntityIds: [],
  })),
  createdAt: '2026-07-15T01:00:00Z',
  updatedAt: '2026-07-15T02:00:00Z',
  completedAt: '2026-07-15T02:00:00Z',
  initialHealthSnapshot: {
    metrics: {
      savings_rate: { value: 0.2, status: 'healthy', source: 'user_estimate' },
      cash_coverage_months: { value: 6.76, status: 'healthy', source: 'ledger' },
      debt_service_ratio: { value: 0.08, status: 'healthy', source: 'ledger' },
    },
    risks: [],
    first_action: { risk: 'review_insurance_coverage', severity: 2 },
    source_legend: {},
  },
}

describe('OnboardingCompletion', () => {
  it('turns completed stages and the three key check-up metrics into centered scenes', () => {
    const scenes = buildOnboardingCompletionScenes(completedState, 'zh-Hans')

    expect(scenes).toHaveLength(10)
    expect(scenes[0]).toEqual({
      key: 'stage-baseline',
      label: '现金流基线',
      value: '已确认',
    })
    expect(scenes).toContainEqual({
      key: 'metric-savings-rate',
      label: '储蓄率 · 用户估算',
      value: '20%',
    })
    expect(scenes).toContainEqual({
      key: 'metric-cash-coverage',
      label: '现金可覆盖月数 · 账本',
      value: '6.76 个月',
    })
    expect(scenes.at(-1)).toEqual({
      key: 'first-action',
      label: '第一项行动',
      value: '检查保险保障',
    })
  })

  it('cycles the centered scenes before revealing Enter Vestry', async () => {
    vi.useFakeTimers()
    try {
      const scenes = buildOnboardingCompletionScenes(completedState, 'zh-Hans')
      render(
        <MemoryRouter>
          <OnboardingCompletion state={completedState} locale="zh-Hans" sceneDurationMs={10} />
        </MemoryRouter>
      )

      expect(screen.getByTestId('onboarding-completion')).toHaveClass(
        'min-h-screen',
        'items-center',
        'justify-center'
      )
      expect(screen.getByTestId('onboarding-completion-scene')).toHaveTextContent('现金流基线')
      expect(screen.queryByRole('link', { name: '进入 Vestry' })).not.toBeInTheDocument()

      for (let index = 0; index < scenes.length; index += 1) {
        await act(async () => {
          await vi.advanceTimersByTimeAsync(11)
        })
      }

      expect(screen.getByRole('link', { name: '进入 Vestry' })).toHaveAttribute('href', '/chat')
    } finally {
      vi.useRealTimers()
    }
  })
})
