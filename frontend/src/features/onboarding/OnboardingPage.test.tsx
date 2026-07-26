import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingGate } from './OnboardingGate'
import {
  OnboardingPage,
  calculateProfileCanvasDragConstraints,
  calculateProfileCanvasFocusTranslation,
  calculateProfileCanvasLogoTranslation,
} from './OnboardingPage'
import { onboardingApi } from './api'
import type { OnboardingState } from './types'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    status: 'authed',
    me: { id: 'user-1', authenticated: true },
  }),
}))

vi.mock('@/pages/ChatPage', () => ({
  default: ({
    fixedSessionId,
    onboardingIntro,
    composerPlaceholder,
    composerAccessory,
    onSessionSettled,
  }: {
    fixedSessionId: string
    onboardingIntro?: string | null
    composerPlaceholder?: string | null
    composerAccessory?: ReactNode
    onSessionSettled?: () => void
  }) => (
    <div data-testid="shared-chat-page">
      <span>{fixedSessionId}</span>
      <span data-testid="onboarding-intro">{onboardingIntro}</span>
      <span data-testid="composer-placeholder">{composerPlaceholder}</span>
      {composerAccessory ? (
        <div data-testid="mock-composer-accessory">{composerAccessory}</div>
      ) : null}
      <button type="button" onClick={onSessionSettled}>
        settle assistant turn
      </button>
    </div>
  ),
}))

vi.mock('./api', () => ({
  onboardingApi: {
    getState: vi.fn(),
    start: vi.fn(),
    saveWelcome: vi.fn(),
    saveDraft: vi.fn(),
    confirm: vi.fn(),
  },
}))

const profileState = (welcomeCompleted: boolean): OnboardingState => ({
  status: 'in_progress',
  currentStep: 'baseline',
  sessionId: 'onboarding-session-1',
  locale: welcomeCompleted ? 'zh-Hans' : null,
  welcomeCompleted,
  profileFocus: 'about_me',
  sectionCompletion: {
    about_me: 0,
    style: 0,
    goals: 0,
    accounts: 0,
    categories: 0,
    budget: 0,
  },
  steps: [
    {
      step: 'baseline',
      status: 'draft',
      draft: welcomeCompleted
        ? {
            reporting_currency: 'HKD',
            preferred_name: '',
            average_monthly_take_home_income: 0,
            average_monthly_all_in_expenses: 0,
            income_stability: 'stable',
            expense_tag_percentages: {},
          }
        : {},
      version: welcomeCompleted ? 1 : 0,
      confirmedEntityIds: [],
    },
    {
      step: 'profile',
      status: 'pending',
      draft: {},
      version: 0,
      confirmedEntityIds: [],
    },
    {
      step: 'accounts',
      status: 'pending',
      draft: {},
      version: 0,
      confirmedEntityIds: [],
    },
    {
      step: 'categories',
      status: 'pending',
      draft: {},
      version: 0,
      confirmedEntityIds: [],
    },
    {
      step: 'budget',
      status: 'pending',
      draft: {},
      version: 0,
      confirmedEntityIds: [],
    },
    {
      step: 'review',
      status: 'pending',
      draft: {},
      version: 0,
      confirmedEntityIds: [],
    },
  ],
  createdAt: '2026-07-11T00:00:00Z',
  updatedAt: '2026-07-11T00:00:00Z',
  completedAt: null,
})

const completedProfileState = (): OnboardingState => {
  const state = profileState(true)
  return {
    ...state,
    status: 'completed',
    currentStep: null,
    steps: state.steps.map((step) => ({ ...step, status: 'confirmed' })),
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
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/onboarding']}>
        <Routes>
          <Route element={<OnboardingGate />}>
            <Route path="/onboarding" element={<OnboardingPage />} />
            <Route path="/chat" element={<div>chat home</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('OnboardingPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.stubEnv('VITE_ONBOARDING_ENABLED', 'true')
    vi.mocked(onboardingApi.getState).mockResolvedValue(profileState(false))
    vi.mocked(onboardingApi.saveWelcome).mockResolvedValue(profileState(true))
  })

  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it('allows the scaled canvas to pan far enough to reveal its right edge beside chat', () => {
    const constraints = calculateProfileCanvasDragConstraints({
      viewportWidth: 2_000,
      formWidth: 1_320,
      scale: 1.7,
      occludedRightWidth: 680,
    })
    const scaledRightEdge = 1_000 + (1_320 * 1.7) / 2
    const visibleRightEdge = 2_000 - 680
    const translationNeeded = visibleRightEdge - scaledRightEdge

    expect(constraints.left).toBeLessThanOrEqual(translationNeeded)
    expect(constraints.right).toBeGreaterThanOrEqual(420)
  })

  it('places the focused field center exactly on the viewport horizontal midline', () => {
    const viewportMidline = 677
    const formCenter = 640
    const fieldCenterAfterScroll = 228
    const targetScale = 1.7
    const translation = calculateProfileCanvasFocusTranslation({
      viewportCenter: viewportMidline,
      formCenter,
      fieldCenter: fieldCenterAfterScroll,
      currentTranslation: 0,
      currentScale: 1,
      targetScale,
      minTranslation: -1_000,
      maxTranslation: 1_000,
    })
    const fieldOffset = fieldCenterAfterScroll - formCenter
    const resultingFieldCenter = formCenter + translation + fieldOffset * targetScale

    expect(resultingFieldCenter).toBeCloseTo(viewportMidline)
  })

  it('centers the real form logo by translating the whole form canvas', () => {
    const viewportMidline = 700
    const formCenter = 650
    const logoCenter = 184
    const scale = 1.65
    const translation = calculateProfileCanvasLogoTranslation({
      viewportCenter: viewportMidline,
      formCenter,
      logoCenter,
      targetScale: scale,
    })
    const resultingLogoCenter = formCenter + translation + (logoCenter - formCenter) * scale

    expect(resultingLogoCenter).toBeCloseTo(viewportMidline)
  })

  it('shows the localized introduction on its own page before mounting chat', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Hello' })).toBeInTheDocument()
    expect(screen.queryByTestId('shared-chat-page')).not.toBeInTheDocument()

    const startControl = screen.getByRole('button', { name: 'Start' })
    expect(startControl).not.toHaveTextContent('Start')
    expect(startControl).toHaveTextContent('→')
    fireEvent.click(startControl)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Language' }), {
      target: { value: 'zh-Hans' },
    })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))

    await waitFor(() => expect(onboardingApi.saveWelcome).toHaveBeenCalledWith('zh-Hans'))
    expect(await screen.findByTestId('onboarding-welcome-intro')).toHaveTextContent(
      '欢迎来到 Vestry，你的私人理财顾问'
    )
    expect(screen.queryByTestId('shared-chat-page')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '继续' }))
    expect(
      await screen.findByTestId('shared-chat-page', undefined, { timeout: 5_500 })
    ).toHaveTextContent('onboarding-session-1')
    expect(screen.getByTestId('onboarding-intro')).toHaveTextContent(
      '在接下来的聊天中，我们会逐步建立'
    )
    expect(screen.getByTestId('composer-placeholder')).toHaveTextContent('和我对话，完善表单…')
    const layout = screen.getByTestId('shared-chat-page').closest('[data-onboarding-layout]')
    const profile = screen.getByTestId('onboarding-profile-region')
    const dotGrid = screen.getByTestId('onboarding-dot-grid')
    const primaryDots = screen.getByTestId('onboarding-dot-grid-primary')
    const boundaryDots = screen.getByTestId('onboarding-dot-grid-boundary')
    const draggableForm = screen.getByTestId('onboarding-draggable-form')
    const chat = screen.getByTestId('shared-chat-page')
    const chatOverlay = screen.getByTestId('onboarding-chat-overlay')
    const chatBoundary = screen.getByTestId('onboarding-chat-boundary')
    expect(layout).toHaveAttribute('data-onboarding-layout', 'form-canvas-floating-chat')
    expect(layout).toHaveClass('bg-zinc-100')
    expect(profile).toHaveClass('absolute', 'items-center', 'justify-center', 'bg-zinc-100')
    expect(dotGrid).toHaveClass('overflow-hidden')
    expect(primaryDots).toHaveClass(
      'h-[76%]',
      'w-[72%]',
      '[background-size:40px_40px]',
      '[mask-image:radial-gradient(ellipse_at_34%_62%,black_0%,black_68%,transparent_92%)]'
    )
    expect(boundaryDots).toHaveClass(
      'left-[57%]',
      'w-[24%]',
      '[background-size:40px_40px]',
      '[mask-image:radial-gradient(ellipse_at_left_center,black_0%,black_56%,transparent_88%)]'
    )
    expect(profile).toContainElement(draggableForm)
    expect(draggableForm.tagName).toBe('FORM')
    expect(
      dotGrid.compareDocumentPosition(draggableForm) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(draggableForm).toHaveClass(
      'max-w-[82rem]',
      'cursor-grab',
      'touch-none',
      'rounded-[24px]',
      'bg-white'
    )
    const initialTransform = draggableForm.style.transform
    fireEvent.pointerDown(draggableForm, {
      button: 0,
      pointerId: 1,
      pointerType: 'mouse',
      isPrimary: true,
      clientX: 320,
      clientY: 320,
    })
    fireEvent.pointerMove(window, {
      buttons: 1,
      pointerId: 1,
      pointerType: 'mouse',
      isPrimary: true,
      clientX: 400,
      clientY: 370,
    })
    await waitFor(() => expect(draggableForm.style.transform).not.toBe(initialTransform))
    fireEvent.pointerUp(window, {
      pointerId: 1,
      pointerType: 'mouse',
      isPrimary: true,
      clientX: 400,
      clientY: 370,
    })
    expect(chatOverlay).toHaveClass('bg-transparent', 'lg:absolute', 'lg:inset-y-0', 'lg:right-0')
    expect(chatOverlay).not.toHaveClass('lg:rounded-[24px]')
    expect(chatBoundary).toHaveClass(
      'bg-[#F4F4F5]',
      '-left-[18rem]',
      'right-0',
      '[mask-image:linear-gradient(to_right,transparent_0,black_18rem,black_100%)]'
    )
    expect(chatOverlay).toContainElement(chat)
    expect(profile.compareDocumentPosition(chat) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows the guide message when a saved welcome state has not started the profile', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue(profileState(true))
    renderPage()

    expect(await screen.findByTestId('shared-chat-page')).toBeInTheDocument()
    expect(screen.getByTestId('onboarding-intro')).toHaveTextContent(
      '现金流基线、个人资料、账户、分类和预算'
    )
    expect(onboardingApi.saveWelcome).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'settle assistant turn' }))
    await waitFor(() => expect(onboardingApi.getState).toHaveBeenCalledTimes(2))
  })

  it('hides the guide message after profile fields have started filling', async () => {
    const startedState = profileState(true)
    startedState.formProgress = {
      currentField: 'baseline.reporting_currency',
      completed: 1,
      total: 18,
      currentStepIndex: 0,
      fields: [],
    }
    vi.mocked(onboardingApi.getState).mockResolvedValue(startedState)
    renderPage()

    expect(await screen.findByTestId('shared-chat-page')).toBeInTheDocument()
    expect(screen.getByTestId('onboarding-intro')).toBeEmptyDOMElement()
  })

  it('replaces the form and chat with the full-screen completion sequence', async () => {
    vi.mocked(onboardingApi.getState)
      .mockResolvedValueOnce(profileState(true))
      .mockResolvedValueOnce(completedProfileState())
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: 'settle assistant turn' }))

    const completion = await screen.findByTestId('onboarding-completion')
    expect(completion).toHaveClass('min-h-screen', 'items-center', 'justify-center')
    expect(screen.getByTestId('onboarding-completion-scene')).toHaveTextContent('现金流基线')
    expect(screen.queryByTestId('shared-chat-page')).not.toBeInTheDocument()
    expect(screen.queryByRole('form', { name: '你的财务资料' })).not.toBeInTheDocument()
  })

  it('moves the profile follow control above the onboarding composer', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue(profileState(true))
    renderPage()

    const profile = await screen.findByTestId('onboarding-profile-region')
    const scroller = profile.querySelector('[data-profile-scroll-surface]')
    expect(scroller).not.toBeNull()
    fireEvent.wheel(scroller as Element)

    const accessory = await screen.findByTestId('mock-composer-accessory')
    const control = screen.getByRole('button', { name: '回到当前项' })
    expect(accessory).toContainElement(control)
    expect(profile).not.toContainElement(control)
    expect(control).toHaveClass(
      'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)]',
      'active:scale-[0.96]'
    )

    fireEvent.click(control)
    await waitFor(() => {
      expect(screen.queryByTestId('mock-composer-accessory')).not.toBeInTheDocument()
    })
  })

  it('keeps the language screen actionable and shows a localized save error', async () => {
    vi.mocked(onboardingApi.saveWelcome).mockRejectedValueOnce(new Error('backend unavailable'))
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByRole('combobox', { name: 'Language' }), {
      target: { value: 'zh-Hans' },
    })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('无法继续，请重试。')
    expect(screen.getByRole('button', { name: '继续' })).toBeEnabled()
    expect(screen.queryByTestId('shared-chat-page')).not.toBeInTheDocument()
  })
})
