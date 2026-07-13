import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { OnboardingProfileForm, profileProgress } from './OnboardingProfileForm'
import type { OnboardingState } from './types'

const readyState: OnboardingState = {
  status: 'in_progress',
  currentStep: 'profile_goals',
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
      step: 'profile_goals',
      status: 'draft',
      version: 4,
      confirmedEntityIds: [],
      draft: {
        about_me: {
          preferred_name: 'Jacky',
          age: 23,
          gender: '男',
          occupation: '学生',
        },
        preferences: {
          language: 'zh-Hans',
          tone: 'balanced',
          explanation_depth: 'standard',
          risk_posture: 'balanced',
        },
        goals: [
          {
            draft_id: 'goal-1',
            title: '储蓄首付',
            target_date: '2028-12-31',
            primary_metric: { target_value: 500_000, unit: 'HKD' },
          },
        ],
      },
    },
  ],
  createdAt: '2026-07-13T00:00:00Z',
  updatedAt: '2026-07-13T00:00:00Z',
  completedAt: null,
}

describe('OnboardingProfileForm', () => {
  it('uses server completion and reaches 50% at the profile checkpoint', () => {
    expect(profileProgress(readyState)).toBe(50)
  })

  it('renders localized draft fields and pauses automatic following after manual scroll', () => {
    const { container } = render(<OnboardingProfileForm state={readyState} locale="zh-Hans" />)

    expect(screen.getByRole('form', { name: '你的财务资料' })).toBeInTheDocument()
    const logo = screen.getByTestId('onboarding-profile-logo')
    expect(logo).toBeInTheDocument()
    expect(logo.querySelector('img')).toHaveClass('-translate-x-[8px]')
    expect(logo.querySelector('img')).not.toHaveClass('scale-150')
    expect(screen.queryByText('你的财务资料')).not.toBeInTheDocument()
    expect(screen.getByRole('group', { name: '关于我' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '沟通风格' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '财务目标' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '称呼' })).toHaveValue('Jacky')
    expect(screen.getByRole('textbox', { name: '目标金额' })).toHaveValue('500000')
    expect(screen.getByRole('textbox', { name: '目标名称' })).toHaveValue('储蓄首付')
    expect(screen.getByRole('textbox', { name: '语言' })).toHaveValue('简体中文')
    expect(screen.getByRole('textbox', { name: '语气' })).toHaveValue('Balanced')
    expect(screen.getByRole('textbox', { name: '解释深度' })).toHaveValue('Standard')
    expect(screen.getByRole('textbox', { name: '风险偏好' })).toHaveValue('Balanced')
    expect(screen.getByRole('textbox', { name: '称呼' })).toHaveClass(
      'border-b',
      'border-zinc-200',
      'bg-transparent',
      'px-0'
    )
    expect(screen.getByRole('textbox', { name: '称呼' })).not.toHaveClass(
      'rounded-[10px]',
      'bg-zinc-50'
    )
    const goal = container.querySelector('[data-profile-goal="0"]')
    expect(goal).toHaveClass('border-t', 'border-zinc-100')
    expect(goal).not.toHaveClass('rounded-[14px]', 'bg-zinc-50')
    expect(goal?.querySelector(':scope > p')).toBeNull()
    expect(container.querySelector('[data-profile-section="goals"]')).toHaveAttribute(
      'data-current',
      'true'
    )
    expect(container.firstElementChild).toHaveClass('bg-white')
    expect(container.querySelector('[data-profile-section="goals"]')).toHaveClass(
      'opacity-35',
      'data-[current=true]:opacity-100'
    )
    expect(container.querySelector('[data-profile-section="goals"] > div')).toHaveClass('mt-2')
    expect(container.querySelector('[data-profile-section="style"] > dl')).toHaveClass('mt-2')
    expect(container.querySelector('[data-profile-section="about_me"]')).not.toHaveAttribute(
      'data-current'
    )

    const scroller = container.querySelector('.overflow-y-auto')
    expect(scroller).not.toBeNull()
    expect(scroller).toHaveClass('scrollbar-hide')
    fireEvent.wheel(scroller as Element)
    expect(screen.getByRole('button', { name: '回到当前项' })).toBeInTheDocument()
  })

  it('moves an updated field to the fixed anchor and highlights that exact field', async () => {
    const initialState: OnboardingState = {
      ...readyState,
      profileFocus: 'goals',
    }
    const { container, rerender } = render(
      <OnboardingProfileForm state={initialState} locale="zh-Hans" />
    )
    const scroller = container.querySelector<HTMLElement>('[data-profile-scroll-surface]')
    const goalAmount = container.querySelector<HTMLElement>(
      '[data-profile-field="goals.0.primary_metric.target_value"]'
    )
    expect(scroller).not.toBeNull()
    expect(goalAmount).not.toBeNull()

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
    vi.spyOn(goalAmount as HTMLElement, 'getBoundingClientRect').mockReturnValue({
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
      steps: [
        {
          ...initialState.steps[0],
          version: 5,
          draft: {
            ...(initialState.steps[0].draft ?? {}),
            goals: [
              {
                draft_id: 'goal-1',
                title: '储蓄首付',
                target_date: '2028-12-31',
                primary_metric: { target_value: 550_000, unit: 'HKD' },
              },
            ],
          },
        },
      ],
    }
    rerender(<OnboardingProfileForm state={nextState} locale="zh-Hans" />)

    await waitFor(() => {
      expect(scrollTo).toHaveBeenCalledWith({ top: 296, behavior: 'smooth' })
    })
    expect(goalAmount).toHaveAttribute('data-current', 'true')
  })

  it('pauses automatic following when the draggable canvas reports manual movement', () => {
    const { rerender } = render(
      <OnboardingProfileForm state={readyState} locale="zh-Hans" pauseFollowRequestKey={0} />
    )

    rerender(
      <OnboardingProfileForm state={readyState} locale="zh-Hans" pauseFollowRequestKey={1} />
    )

    expect(screen.getByRole('button', { name: '回到当前项' })).toBeInTheDocument()
  })
})
