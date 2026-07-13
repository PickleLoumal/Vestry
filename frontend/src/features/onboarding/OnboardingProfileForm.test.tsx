import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { OnboardingProfileForm, profileProgress } from './OnboardingProfileForm'
import type { OnboardingState } from './types'

const readyState: OnboardingState = {
  status: 'in_progress',
  currentStep: 'profile',
  sessionId: 'onboarding-session-1',
  locale: 'zh-Hans',
  welcomeCompleted: true,
  profileFocus: 'profile_ready',
  sectionCompletion: {
    about_me: 1,
    style: 1,
    goals: 1,
    accounts: 0,
    categories: 0,
    budget: 0,
  },
  steps: [
    {
      step: 'baseline',
      status: 'reviewed',
      version: 2,
      confirmedEntityIds: [],
      draft: {
        reporting_currency: 'HKD',
        preferred_name: 'Jacky',
        average_monthly_take_home_income: 30_000,
        average_monthly_all_in_expenses: 20_000,
        income_stability: 'stable',
        expense_tag_percentages: {
          'Fixed Expenses': 50,
          'Daily Expenses': 40,
          'Unexpected Expenses': 10,
        },
      },
    },
    {
      step: 'profile',
      status: 'draft',
      version: 1,
      confirmedEntityIds: [],
      draft: {
        age_band: '25_34',
        employment_status: 'student',
        risk_posture: 'balanced',
        primary_financial_goal: '建立六个月应急储备',
      },
    },
    { step: 'accounts', status: 'pending', version: 0, confirmedEntityIds: [], draft: {} },
    { step: 'categories', status: 'pending', version: 0, confirmedEntityIds: [], draft: {} },
    { step: 'budget', status: 'pending', version: 0, confirmedEntityIds: [], draft: {} },
    { step: 'review', status: 'pending', version: 0, confirmedEntityIds: [], draft: {} },
  ],
  createdAt: '2026-07-13T00:00:00Z',
  updatedAt: '2026-07-13T00:00:00Z',
  completedAt: null,
}

function renderForm(state = readyState, props: { pauseFollowRequestKey?: number } = {}) {
  return render(
    <MemoryRouter>
      <OnboardingProfileForm state={state} locale="zh-Hans" {...props} />
    </MemoryRouter>
  )
}

describe('OnboardingProfileForm', () => {
  it('uses six-stage review progress', () => {
    expect(profileProgress(readyState)).toBe(25)
  })

  it('keeps the original white form styling while rendering the new baseline and profile fields', () => {
    const { container } = renderForm()

    expect(screen.getByRole('form', { name: '你的财务资料' })).toBeInTheDocument()
    const logo = screen.getByTestId('onboarding-profile-logo')
    expect(logo.querySelector('img')).toHaveClass('-translate-x-[8px]')
    expect(screen.getByRole('group', { name: '现金流基线' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '关于我' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '称呼' })).toHaveValue('Jacky')
    expect(screen.getByRole('textbox', { name: '平均每月到手收入' })).toHaveValue('30000')
    expect(screen.getByRole('textbox', { name: '职业状态' })).toHaveValue('Student')
    expect(screen.getByRole('textbox', { name: '主要财务目标' })).toHaveValue('建立六个月应急储备')
    expect(screen.getByRole('textbox', { name: '称呼' })).toHaveClass(
      'border-b',
      'border-zinc-200',
      'bg-transparent',
      'px-0'
    )
    expect(container.firstElementChild).toHaveClass('bg-white')
    expect(container.querySelector('[data-profile-section="profile"]')).toHaveAttribute(
      'data-current',
      'true'
    )
    expect(container.querySelector('[data-profile-section="baseline"]')).toHaveClass(
      'opacity-35',
      'data-[current=true]:opacity-100'
    )
    expect(screen.getByRole('group', { name: '账户' })).toHaveTextContent('尚未开始')

    const scroller = container.querySelector('.overflow-y-auto')
    fireEvent.wheel(scroller as Element)
    expect(screen.getByRole('button', { name: '回到当前项' })).toBeInTheDocument()
  })

  it('moves an updated field to the fixed anchor and highlights that field', async () => {
    const initialState: OnboardingState = { ...readyState, currentStep: 'baseline' }
    const { container, rerender } = render(
      <MemoryRouter>
        <OnboardingProfileForm state={initialState} locale="zh-Hans" />
      </MemoryRouter>
    )
    const scroller = container.querySelector<HTMLElement>('[data-profile-scroll-surface]')
    const income = container.querySelector<HTMLElement>(
      '[data-profile-field="baseline.average_monthly_take_home_income"]'
    )
    expect(scroller).not.toBeNull()
    expect(income).not.toBeNull()

    const scrollTo = vi.fn()
    Object.defineProperty(scroller as HTMLElement, 'scrollTo', {
      configurable: true,
      value: scrollTo,
    })
    vi.spyOn(scroller as HTMLElement, 'getBoundingClientRect').mockReturnValue({
      top: 100,
      left: 0,
      right: 800,
      bottom: 700,
      width: 800,
      height: 600,
      x: 0,
      y: 100,
      toJSON: () => ({}),
    })
    vi.spyOn(income as HTMLElement, 'getBoundingClientRect').mockReturnValue({
      top: 420,
      left: 0,
      right: 300,
      bottom: 470,
      width: 300,
      height: 50,
      x: 0,
      y: 420,
      toJSON: () => ({}),
    })

    const nextState: OnboardingState = {
      ...initialState,
      steps: initialState.steps.map((step) =>
        step.step === 'baseline'
          ? {
              ...step,
              version: 3,
              draft: {
                ...step.draft,
                average_monthly_take_home_income: 32_000,
              },
            }
          : step
      ),
    }
    rerender(
      <MemoryRouter>
        <OnboardingProfileForm state={nextState} locale="zh-Hans" />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(scrollTo).toHaveBeenCalledWith({ top: 296, behavior: 'smooth' })
    })
    expect(income).toHaveAttribute('data-current', 'true')
  })

  it('pauses automatic following when the draggable canvas reports manual movement', () => {
    const { rerender } = renderForm(readyState, { pauseFollowRequestKey: 0 })

    rerender(
      <MemoryRouter>
        <OnboardingProfileForm state={readyState} locale="zh-Hans" pauseFollowRequestKey={1} />
      </MemoryRouter>
    )

    expect(screen.getByRole('button', { name: '回到当前项' })).toBeInTheDocument()
  })

  it('shows the first check-up and Enter Vestry action inside the original form', () => {
    const completed: OnboardingState = {
      ...readyState,
      status: 'completed',
      currentStep: null,
      completedAt: '2026-07-13T12:00:00Z',
      steps: readyState.steps.map((step) => ({ ...step, status: 'confirmed' })),
      initialHealthSnapshot: {
        metrics: {
          savings_rate: { value: 0.33, status: 'healthy', source: 'user_estimate' },
        },
        risks: [],
        first_action: { risk: 'cash_coverage', severity: 3 },
        source_legend: {},
      },
    }

    renderForm(completed)
    expect(screen.getByRole('group', { name: '最终确认与财务体检' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Savings Rate · User Estimate' })).toHaveValue(
      '0.33'
    )
    expect(screen.getByRole('link', { name: '进入 Vestry' })).toHaveAttribute('href', '/chat')
  })
})
