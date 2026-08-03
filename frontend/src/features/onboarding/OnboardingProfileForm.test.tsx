import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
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
        household_responsibilities: ['dependent_children', 'pets'],
        off_ledger_assets: ['investment_portfolio'],
        housing_status: 'rent',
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
    const reportingCurrency = screen.getByRole('textbox', { name: '币种' })
    expect(reportingCurrency).toHaveValue('HKD')
    expect(
      reportingCurrency.closest('[data-profile-field]')?.querySelector('[data-currency-flag] img')
    ).toHaveAttribute('src', 'https://flagcdn.com/w80/hk.png')
    expect(screen.getByLabelText('平均每月到手收入')).toHaveTextContent('30,000 HKD')
    expect(screen.getByLabelText('平均每月总支出')).toHaveTextContent('20,000 HKD')
    expect(
      screen.getByLabelText('平均每月到手收入').querySelector('[data-currency-flag]')
    ).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '收入稳定性' })).toHaveValue('稳定')
    expect(screen.getByRole('textbox', { name: '职业状态' })).toHaveValue('学生')
    expect(screen.getByRole('textbox', { name: '主要财务目标' })).toHaveValue('建立六个月应急储备')
    expect(screen.getByRole('textbox', { name: '家庭责任' })).toHaveValue('未成年子女、宠物')
    expect(screen.getByRole('textbox', { name: '账外资产' })).toHaveValue('投资组合')
    expect(screen.getByRole('textbox', { name: '居住情况' })).toHaveValue('租住')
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

    const scroller = container.querySelector('[data-profile-scroll-surface]')
    fireEvent.wheel(scroller as Element)
    expect(screen.queryByRole('button', { name: '回到当前项' })).not.toBeInTheDocument()
  })

  it('keeps its natural height instead of creating an inner scroll area', () => {
    const { container } = renderForm()
    const form = screen.getByRole('form', { name: '你的财务资料' })
    const content = container.querySelector('[data-profile-scroll-surface]')

    expect(form).toHaveClass('h-auto', 'min-h-full', 'shrink-0')
    expect(form).not.toHaveClass('h-full', 'min-h-0')
    expect(content).toHaveClass('overflow-visible')
    expect(content).not.toHaveClass('overflow-y-auto', 'flex-1')
  })

  it('keeps zoom controls at the canvas bottom-left and lets the user change scale', async () => {
    const geometry = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function () {
        return profileEntranceRect(this, true)
      })
    const onFollowUpdatesChange = vi.fn()

    try {
      render(
        <MemoryRouter>
          <div data-onboarding-profile-region>
            <OnboardingProfileForm
              state={readyState}
              locale="zh-Hans"
              draggableCanvas
              onFollowUpdatesChange={onFollowUpdatesChange}
            />
          </div>
        </MemoryRouter>
      )

      const controls = screen.getByTestId('onboarding-canvas-zoom-controls')
      const form = screen.getByTestId('onboarding-draggable-form')
      expect(controls).toHaveClass('absolute', 'bottom-6', 'left-6')

      fireEvent.click(screen.getByRole('button', { name: '放大画布' }))

      await waitFor(() => {
        expect(form.style.transform).toContain('scale(1.2)')
      })
      expect(onFollowUpdatesChange).toHaveBeenLastCalledWith(false)

      fireEvent.click(screen.getByRole('button', { name: '缩小画布' }))

      await waitFor(() => {
        expect(form.style.transform).toBe('none')
      })
    } finally {
      geometry.mockRestore()
    }
  })

  it('shows the three baseline expense shares as simple form fields', () => {
    const { container } = renderForm()
    const baseline = container.querySelector('[data-profile-section="baseline"]')

    expect(screen.queryByTestId('baseline-percentage-strip')).not.toBeInTheDocument()
    expect(baseline?.querySelector(':scope > dl')?.children).toHaveLength(8)
    const fixedPercentage = screen.getByRole('textbox', { name: '固定支出比例' })
    expect(fixedPercentage).toHaveValue('50')
    expect(screen.getByRole('textbox', { name: '日常支出比例' })).toHaveValue('40')
    expect(screen.getByRole('textbox', { name: '意外支出比例' })).toHaveValue('10')
  })

  it('renders every account as its own row instead of mixing records in one grid', () => {
    const accountsState: OnboardingState = {
      ...readyState,
      currentStep: 'accounts',
      steps: readyState.steps.map((step) => {
        if (step.step === 'accounts') {
          return {
            ...step,
            status: 'draft',
            draft: {
              cash_accounts: [
                {
                  name: 'HSBC One',
                  balance: 1000,
                  currency_code: 'HKD',
                },
                {
                  name: 'Mox Savings',
                  balance: 2500,
                  currency_code: 'HKD',
                },
              ],
              credit_cards: [
                {
                  draft_id: 'card-visa',
                  name: 'Visa',
                  card_network: 'visa',
                  card_last4: '1234',
                  currency_code: 'HKD',
                  bank_total_exposure: 400,
                  credit_limit: 10_000,
                },
                {
                  draft_id: 'card-mastercard',
                  name: 'Mastercard',
                  card_network: 'mastercard',
                  card_last4: '5678',
                  currency_code: 'USD',
                  bank_total_exposure: 200,
                  credit_limit: 5000,
                },
              ],
              installments: [
                {
                  name: 'Laptop',
                  credit_card_draft_id: 'card-visa',
                  amount_basis: 'repayment_total',
                  amount: 12_000,
                  fee_basis: 'none',
                },
                {
                  name: 'Phone',
                  credit_card_draft_id: 'card-mastercard',
                  amount_basis: 'repayment_total',
                  amount: 1200,
                  fee_basis: 'none',
                },
              ],
              has_subscriptions: true,
              subscriptions: [
                {
                  name: 'Netflix',
                  amount: 88,
                  currency: 'HKD',
                  schedule: {
                    frequency: 'monthly',
                    effective_from: '2026-07-21',
                    timezone: 'Asia/Hong_Kong',
                    day_mode: 'day_of_month',
                    day_of_month: 21,
                  },
                  account_draft_id: 'card-visa',
                },
              ],
            },
          }
        }
        if (step.step === 'budget') {
          return {
            ...step,
            status: 'draft',
            draft: {
              month: '2026-08',
              currency: 'USD',
              planned_monthly_savings: 5000,
              ordinary_expense_budget: 12_500,
            },
          }
        }
        return step
      }),
    }

    const { container } = renderForm(accountsState)
    const cashRows = container.querySelectorAll('[data-profile-account-row="cash"]')
    const cardRows = container.querySelectorAll('[data-profile-account-row="card"]')
    const installmentRows = container.querySelectorAll('[data-profile-account-row="installment"]')
    const subscriptionRows = container.querySelectorAll('[data-profile-account-row="subscription"]')

    expect(cashRows).toHaveLength(2)
    expect(cardRows).toHaveLength(2)
    expect(installmentRows).toHaveLength(2)
    expect(subscriptionRows).toHaveLength(1)
    expect(cashRows[0]?.children).toHaveLength(2)
    expect(cardRows[0]?.children).toHaveLength(5)
    expect(installmentRows[0]?.children).toHaveLength(3)
    expect(screen.getByLabelText('1,000 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('10,000 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('1,200 USD')).toBeInTheDocument()
    expect(screen.getAllByRole('textbox', { name: '卡组织' })[0]).toHaveValue('Visa')
    expect(screen.getAllByRole('textbox', { name: '末四位' })[0]).toHaveValue('1234')
    expect(screen.getByRole('textbox', { name: '频率' })).toHaveValue('每月')
    expect(screen.queryByText('还款行为')).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '扣款账户' })).toHaveValue('Visa')
    expect(screen.getByLabelText('计划每月储蓄')).toHaveTextContent('5,000 USD')
    expect(screen.getByLabelText('普通支出预算')).toHaveTextContent('12,500 USD')
    expect(screen.getByRole('group', { name: '账户' })).not.toHaveTextContent('余额日期')
    expect(screen.getByRole('group', { name: '账户' })).not.toHaveTextContent('币种')
    expect(screen.getByRole('group', { name: '预算' })).not.toHaveTextContent('币种')
  })

  it('shows every completed section at full opacity during final review', () => {
    const reviewState: OnboardingState = {
      ...readyState,
      currentStep: 'review',
      steps: readyState.steps.map((step) =>
        step.step === 'review'
          ? { ...step, status: 'draft' }
          : { ...step, status: 'reviewed', draft: step.draft || {} }
      ),
    }

    const { container } = renderForm(reviewState)
    const sections = container.querySelectorAll('[data-profile-section]')

    expect(sections.length).toBeGreaterThan(1)
    for (const section of sections) {
      expect(section).toHaveAttribute('data-current', 'true')
    }
  })

  it('groups category nodes under one expense and one income subtitle', () => {
    const categoriesState: OnboardingState = {
      ...readyState,
      currentStep: 'categories',
      steps: readyState.steps.map((step) =>
        step.step === 'categories'
          ? {
              ...step,
              status: 'draft',
              draft: {
                hierarchy_mode: 'multi',
                categories: [
                  { draft_id: 'expense-housing', name: 'Housing', category_type: 'expense' },
                  {
                    draft_id: 'expense-housing-rent',
                    name: 'Rent',
                    category_type: 'expense',
                    parent_draft_id: 'expense-housing',
                  },
                  {
                    draft_id: 'expense-housing-utilities',
                    name: 'Utilities',
                    category_type: 'expense',
                    parent_draft_id: 'expense-housing',
                  },
                  { draft_id: 'expense-food', name: 'Food', category_type: 'expense' },
                  {
                    draft_id: 'income-employment',
                    name: 'Employment',
                    category_type: 'income',
                  },
                  {
                    draft_id: 'income-employment-salary',
                    name: 'Salary',
                    category_type: 'income',
                    parent_draft_id: 'income-employment',
                  },
                ],
              },
            }
          : step
      ),
    }

    const { container } = renderForm(categoriesState)
    const categoriesSection = screen.getByRole('group', { name: '分类' })

    expect(within(categoriesSection).getByRole('textbox', { name: '分类层级' })).toHaveValue('多层')
    expect(within(categoriesSection).getAllByText('支出')).toHaveLength(1)
    expect(within(categoriesSection).getAllByText('收入')).toHaveLength(1)
    expect(container.querySelectorAll('[data-category-depth="0"]')).toHaveLength(3)
    expect(container.querySelectorAll('[data-category-depth="1"]')).toHaveLength(3)
    const rentNode = screen
      .getByLabelText('Rent')
      .closest('[data-category-node="expense-housing-rent"]')
    const utilitiesNode = screen
      .getByLabelText('Utilities')
      .closest('[data-category-node="expense-housing-utilities"]')
    const housingNode = screen
      .getByLabelText('Housing')
      .closest('[data-category-node="expense-housing"]')
    const housingChildren = housingNode?.querySelector('[data-category-children]')

    expect(rentNode).toBeInTheDocument()
    expect(housingChildren?.querySelectorAll('[data-category-spine]')).toHaveLength(1)
    expect(housingChildren).toHaveClass('mt-3', 'ml-2', 'pl-4')
    expect(housingChildren?.querySelector('[data-category-spine]')).toHaveClass('-top-2')
    expect(
      housingChildren?.querySelectorAll('[data-category-connector-continuation]')
    ).toHaveLength(0)
    expect(rentNode?.querySelector('[data-category-connector]')).toHaveClass(
      '-left-4',
      'h-2.5',
      'w-2',
      'rounded-bl-[6px]',
      'border-b',
      'border-l'
    )
    expect(rentNode?.querySelector('[data-category-connector] svg')).not.toBeInTheDocument()
    expect(utilitiesNode).toHaveAttribute('data-category-last', 'true')
    expect(utilitiesNode?.querySelector('[data-category-spine-mask]')).toBeInTheDocument()
    expect(
      screen.getByLabelText('Salary').closest('[data-category-node="income-employment-salary"]')
    ).toBeInTheDocument()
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
      expect(screen.getByLabelText('平均每月到手收入')).toHaveTextContent('30,000 USD')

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
      expect(screen.getByLabelText('平均每月到手收入')).toHaveTextContent('42,000 USD')
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps the follow control out of the form when automatic following is paused', () => {
    const { rerender } = renderForm(readyState, { pauseFollowRequestKey: 0 })

    rerender(
      <MemoryRouter>
        <OnboardingProfileForm state={readyState} locale="zh-Hans" pauseFollowRequestKey={1} />
      </MemoryRouter>
    )

    expect(screen.queryByRole('button', { name: '回到当前项' })).not.toBeInTheDocument()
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

  it('keeps completion stages, check-up metrics, and the Enter Vestry action out of the form', () => {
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
    expect(screen.queryByRole('group', { name: '最终确认与财务体检' })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('textbox', { name: 'Savings Rate · User Estimate' })
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: '进入 Vestry' })).not.toBeInTheDocument()
  })
})
