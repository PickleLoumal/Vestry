import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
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

function profileEntranceRect(element: HTMLElement, geometryReady: boolean): DOMRect {
  const rect = (left: number, top: number, width: number, height: number) =>
    ({
      left,
      top,
      right: left + width,
      bottom: top + height,
      width,
      height,
      x: left,
      y: top,
      toJSON: () => ({}),
    }) as DOMRect
  if (!geometryReady) return rect(0, 0, 0, 0)
  if (element.hasAttribute('data-onboarding-profile-region')) return rect(0, 0, 1_200, 800)
  if (element.getAttribute('data-testid') === 'onboarding-draggable-form') {
    return rect(100, 80, 1_000, 640)
  }
  if (element.getAttribute('data-testid') === 'onboarding-profile-logo') {
    return rect(124, 104, 32, 32)
  }
  if (element.tagName === 'IMG' && element.closest('[data-testid="onboarding-profile-logo"]')) {
    return rect(116, 104, 32, 32)
  }
  if (element.hasAttribute('data-profile-scroll-surface')) return rect(100, 130, 1_000, 590)
  if (element.hasAttribute('data-profile-field')) {
    const order = Number(element.dataset.animationOrder ?? 0)
    return rect(140 + (order % 4) * 220, 190 + Math.floor(order / 4) * 90, 180, 50)
  }
  return rect(0, 0, 0, 0)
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
    expect(screen.getByRole('textbox', { name: '称呼' })).toHaveClass('bg-transparent', 'px-0')
    expect(screen.getByRole('textbox', { name: '称呼' })).not.toHaveClass('border-b')
    expect(screen.getByText('职业状态')).toHaveClass('data-[current=true]:text-zinc-950')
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

  it('reveals and moves the actual form around its own logo during the entrance', async () => {
    vi.useFakeTimers()
    let geometryReady = false
    const geometry = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function () {
        return profileEntranceRect(this, geometryReady)
      })
    const onEntranceReveal = vi.fn()
    const onEntranceComplete = vi.fn()
    const rerenderedOnEntranceComplete = vi.fn()

    try {
      const { rerender, unmount } = render(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={readyState}
              locale="zh-Hans"
              draggableCanvas
              entranceActive
              onEntranceReveal={onEntranceReveal}
              onEntranceComplete={onEntranceComplete}
            />
          </div>
        </MemoryRouter>
      )
      const form = screen.getByTestId('onboarding-draggable-form')
      const logo = screen.getByTestId('onboarding-profile-logo')
      const content = form.querySelector('[data-profile-scroll-surface]')

      expect(form).toHaveAttribute('data-onboarding-entrance-stage', 'positioning')
      expect(onEntranceComplete).not.toHaveBeenCalled()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })
      expect(form).toHaveAttribute('data-onboarding-entrance-stage', 'positioning')

      geometryReady = true
      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })
      rerender(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={readyState}
              locale="zh-Hans"
              draggableCanvas
              entranceActive
              onEntranceReveal={onEntranceReveal}
              onEntranceComplete={rerenderedOnEntranceComplete}
            />
          </div>
        </MemoryRouter>
      )
      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })

      expect(form).toContainElement(logo)
      expect(screen.getAllByTestId('onboarding-profile-logo')).toHaveLength(1)
      expect(form).toHaveAttribute('data-onboarding-entrance-stage', 'logo')
      const translateX = Number(form.style.transform.match(/translateX\(([-\d.]+)px\)/)?.[1])
      const translateY = Number(form.style.transform.match(/translateY\(([-\d.]+)px\)/)?.[1])
      expect(translateX).toBeCloseTo(772.2)
      expect(translateY).toBeCloseTo(462)
      expect(form.style.transform).toContain('scale(1.65)')
      expect(content).toHaveAttribute('aria-hidden', 'true')
      expect(onEntranceComplete).not.toHaveBeenCalled()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_450)
      })

      expect(form).toHaveAttribute('data-onboarding-entrance-stage', 'form')
      expect(content).not.toHaveAttribute('aria-hidden')
      expect(onEntranceReveal).toHaveBeenCalledTimes(1)
      expect(onEntranceComplete).not.toHaveBeenCalled()
      unmount()
    } finally {
      geometry.mockRestore()
      vi.useRealTimers()
    }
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
      expect(scrollTo).toHaveBeenCalledWith({ top: 45, behavior: 'smooth' })
    })
    expect(income).toHaveAttribute('data-current', 'true')
  })

  it('focuses and types a batch of updated fields one at a time', async () => {
    vi.useFakeTimers()
    try {
      const initialState: OnboardingState = { ...readyState, currentStep: 'baseline' }
      const onActiveFieldChange = vi.fn()
      const { rerender } = render(
        <MemoryRouter>
          <OnboardingProfileForm
            state={initialState}
            locale="zh-Hans"
            onActiveFieldChange={onActiveFieldChange}
          />
        </MemoryRouter>
      )
      const nextState: OnboardingState = {
        ...initialState,
        formProgress: {
          currentField: null,
          completed: 8,
          total: 26,
          currentStepIndex: 0,
          fields: [
            { key: 'baseline.preferred_name', step: 'baseline', status: 'completed' },
            { key: 'baseline.reporting_currency', step: 'baseline', status: 'completed' },
            {
              key: 'baseline.average_monthly_take_home_income',
              step: 'baseline',
              status: 'completed',
            },
          ],
        },
        steps: initialState.steps.map((step) =>
          step.step === 'baseline'
            ? {
                ...step,
                version: 3,
                draft: {
                  ...step.draft,
                  preferred_name: 'Ada',
                  reporting_currency: 'USD',
                  average_monthly_take_home_income: 42_000,
                },
              }
            : step
        ),
      }

      rerender(
        <MemoryRouter>
          <OnboardingProfileForm
            state={nextState}
            locale="zh-Hans"
            onActiveFieldChange={onActiveFieldChange}
          />
        </MemoryRouter>
      )

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(onActiveFieldChange).toHaveBeenLastCalledWith('baseline.preferred_name')
      expect(screen.getByRole('textbox', { name: '称呼' })).toHaveValue('Jacky')
      expect(screen.getByRole('textbox', { name: '平均每月到手收入' })).toHaveValue('30000')

      for (let fieldIndex = 0; fieldIndex < 3; fieldIndex += 1) {
        await act(async () => {
          await vi.runAllTimersAsync()
        })
      }
      expect(onActiveFieldChange.mock.calls.map(([fieldKey]) => fieldKey)).toEqual([
        'baseline.preferred_name',
        'baseline.reporting_currency',
        'baseline.average_monthly_take_home_income',
        null,
      ])
      expect(screen.getByRole('textbox', { name: '称呼' })).toHaveValue('Ada')
      expect(screen.getByRole('textbox', { name: '币种' })).toHaveValue('USD')
      expect(screen.getByRole('textbox', { name: '平均每月到手收入' })).toHaveValue('42000')
    } finally {
      vi.useRealTimers()
    }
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

  it('returns to the next pending field instead of a section or the last changed field', async () => {
    vi.useFakeTimers()
    let geometryReady = false
    const geometry = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function () {
        return profileEntranceRect(this, geometryReady)
      })
    const incompleteProfile: OnboardingState = {
      ...readyState,
      formProgress: {
        currentField: 'profile.employment_status',
        completed: 9,
        total: 26,
        currentStepIndex: 1,
        fields: [
          { key: 'profile.age_band', step: 'profile', status: 'completed' },
          { key: 'profile.employment_status', step: 'profile', status: 'current' },
          { key: 'profile.risk_posture', step: 'profile', status: 'pending' },
          { key: 'profile.primary_financial_goal', step: 'profile', status: 'pending' },
        ],
      },
      steps: readyState.steps.map((step) =>
        step.step === 'profile'
          ? {
              ...step,
              draft: {
                age_band: 'under_25',
                employment_status: '',
                risk_posture: '',
                primary_financial_goal: '',
              },
            }
          : step
      ),
    }
    const onActiveFieldChange = vi.fn()
    try {
      const { container, rerender } = render(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={incompleteProfile}
              locale="zh-Hans"
              draggableCanvas
              pauseFollowRequestKey={1}
              onActiveFieldChange={onActiveFieldChange}
            />
          </div>
        </MemoryRouter>
      )

      rerender(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={incompleteProfile}
              locale="zh-Hans"
              draggableCanvas
              pauseFollowRequestKey={1}
              followUpdatesRequestKey={1}
              onActiveFieldChange={onActiveFieldChange}
            />
          </div>
        </MemoryRouter>
      )

      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })
      geometryReady = true
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000)
      })

      const employmentField = container.querySelector(
        '[data-profile-field="profile.employment_status"]'
      )
      const form = screen.getByTestId('onboarding-draggable-form')
      expect(employmentField).toHaveAttribute('data-current', 'true')
      expect(employmentField?.querySelector('span')).toHaveAttribute('data-current', 'true')
      expect(onActiveFieldChange).toHaveBeenLastCalledWith('profile.employment_status')
      expect(form.style.transform).toContain('scale(1.7)')
    } finally {
      geometry.mockRestore()
      vi.useRealTimers()
    }
  })

  it('resumes camera tracking through queued fields after manual movement', async () => {
    vi.useFakeTimers()
    let geometryReady = false
    const focusedFields: string[] = []
    const geometry = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function () {
        if (geometryReady && this.hasAttribute('data-profile-field')) {
          focusedFields.push(this.getAttribute('data-profile-field') ?? '')
        }
        return profileEntranceRect(this, geometryReady)
      })
    const incompleteProfile: OnboardingState = {
      ...readyState,
      formProgress: {
        currentField: 'profile.employment_status',
        completed: 9,
        total: 26,
        currentStepIndex: 1,
        fields: [
          { key: 'profile.age_band', step: 'profile', status: 'completed' },
          { key: 'profile.employment_status', step: 'profile', status: 'current' },
          { key: 'profile.risk_posture', step: 'profile', status: 'pending' },
          { key: 'profile.primary_financial_goal', step: 'profile', status: 'pending' },
        ],
      },
      steps: readyState.steps.map((step) =>
        step.step === 'profile'
          ? {
              ...step,
              draft: {
                age_band: 'under_25',
                employment_status: '',
                risk_posture: '',
                primary_financial_goal: '',
              },
            }
          : step
      ),
    }
    const updatedProfile: OnboardingState = {
      ...incompleteProfile,
      formProgress: {
        currentField: 'profile.primary_financial_goal',
        completed: 11,
        total: 26,
        currentStepIndex: 1,
        fields: [
          { key: 'profile.age_band', step: 'profile', status: 'completed' },
          { key: 'profile.employment_status', step: 'profile', status: 'completed' },
          { key: 'profile.risk_posture', step: 'profile', status: 'completed' },
          { key: 'profile.primary_financial_goal', step: 'profile', status: 'current' },
        ],
      },
      steps: incompleteProfile.steps.map((step) =>
        step.step === 'profile'
          ? {
              ...step,
              version: step.version + 1,
              draft: {
                ...step.draft,
                employment_status: 'student',
                risk_posture: 'balanced',
              },
            }
          : step
      ),
    }

    try {
      const { rerender } = render(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={incompleteProfile}
              locale="zh-Hans"
              draggableCanvas
              pauseFollowRequestKey={1}
            />
          </div>
        </MemoryRouter>
      )

      rerender(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={updatedProfile}
              locale="zh-Hans"
              draggableCanvas
              pauseFollowRequestKey={1}
            />
          </div>
        </MemoryRouter>
      )

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })

      rerender(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={updatedProfile}
              locale="zh-Hans"
              draggableCanvas
              pauseFollowRequestKey={1}
              followUpdatesRequestKey={1}
            />
          </div>
        </MemoryRouter>
      )

      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })
      geometryReady = true
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000)
      })

      expect(focusedFields[0]).toBe('profile.employment_status')

      await act(async () => {
        await vi.advanceTimersByTimeAsync(600)
      })

      expect(focusedFields).toContain('profile.risk_posture')
      expect(focusedFields).not.toContain('profile.primary_financial_goal')
    } finally {
      geometry.mockRestore()
      vi.useRealTimers()
    }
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
