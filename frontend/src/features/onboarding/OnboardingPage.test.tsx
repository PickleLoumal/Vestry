import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingGate } from './OnboardingGate'
import { OnboardingPage } from './OnboardingPage'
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
    vi.mocked(onboardingApi.getState).mockResolvedValue(profileState(false))
    vi.mocked(onboardingApi.saveWelcome).mockResolvedValue(profileState(true))
  })

  it('finishes two deterministic welcome scenes before mounting chat', async () => {
    renderPage()

    expect(await screen.findByText('Hello')).toBeInTheDocument()
    expect(screen.queryByTestId('shared-chat-page')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByRole('combobox', { name: 'Language' }), {
      target: { value: 'zh-Hans' },
    })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))

    await waitFor(() => expect(onboardingApi.saveWelcome).toHaveBeenCalledWith('zh-Hans'))
    expect(await screen.findByTestId('shared-chat-page')).toHaveTextContent('onboarding-session-1')
    expect(screen.getByTestId('onboarding-intro')).toHaveTextContent(
      '你好，我是 Vestry，你的私人理财顾问'
    )
    expect(screen.getByTestId('composer-placeholder')).toBeEmptyDOMElement()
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
      '[mask-image:radial-gradient(ellipse_at_34%_62%,black_0%,black_48%,transparent_88%)]'
    )
    expect(boundaryDots).toHaveClass(
      'left-[57%]',
      'w-[24%]',
      '[background-size:40px_40px]',
      '[mask-image:radial-gradient(ellipse_at_left_center,black_0%,transparent_78%)]'
    )
    expect(profile).toContainElement(draggableForm)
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

  it('resumes the deterministic intro without sending an automatic AI turn', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue(profileState(true))
    renderPage()

    expect(await screen.findByTestId('shared-chat-page')).toBeInTheDocument()
    expect(screen.getByTestId('onboarding-intro')).not.toBeEmptyDOMElement()
    expect(onboardingApi.saveWelcome).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'settle assistant turn' }))
    await waitFor(() => expect(onboardingApi.getState).toHaveBeenCalledTimes(2))
  })

  it('moves the profile follow control above the onboarding composer', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue(profileState(true))
    renderPage()

    const profile = await screen.findByTestId('onboarding-profile-region')
    const scroller = profile.querySelector('.overflow-y-auto')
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
