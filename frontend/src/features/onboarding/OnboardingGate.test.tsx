import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingGate, useOnboarding } from './OnboardingGate'
import { onboardingApi } from './api'
import type { OnboardingState } from './types'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    status: 'authed',
    me: { id: 'user-1', authenticated: true },
  }),
}))

vi.mock('./api', () => ({
  onboardingApi: {
    getState: vi.fn(),
    start: vi.fn(),
  },
}))

const inProgressState: OnboardingState = {
  status: 'in_progress',
  currentStep: 'baseline',
  sessionId: 'onboarding-session-1',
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
  steps: [
    {
      step: 'baseline',
      status: 'pending',
      draft: null,
      version: 0,
      confirmedEntityIds: [],
    },
  ],
  createdAt: '2026-07-11T00:00:00Z',
  updatedAt: '2026-07-11T00:00:00Z',
  completedAt: null,
}

function LocationProbe() {
  return <div data-testid="location">{useLocation().pathname}</div>
}

function PauseHarness() {
  const { pause } = useOnboarding()
  const navigate = useNavigate()
  return (
    <button
      type="button"
      onClick={() => {
        pause()
        navigate('/chat')
      }}
    >
      pause setup
    </button>
  )
}

function renderGate(initialPath = '/chat', onboardingElement = <LocationProbe />) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route element={<OnboardingGate />}>
            <Route path="/chat" element={<LocationProbe />} />
            <Route path="/onboarding" element={onboardingElement} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('OnboardingGate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.sessionStorage.clear()
    vi.mocked(onboardingApi.getState).mockResolvedValue(inProgressState)
  })

  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it('skips onboarding by default without loading setup state', async () => {
    renderGate('/chat')

    expect(await screen.findByTestId('location')).toHaveTextContent('/chat')
    expect(onboardingApi.getState).not.toHaveBeenCalled()
    expect(onboardingApi.start).not.toHaveBeenCalled()
  })

  it('redirects the disabled onboarding route back to chat', async () => {
    renderGate('/onboarding')

    expect(await screen.findByTestId('location')).toHaveTextContent('/chat')
    expect(onboardingApi.getState).not.toHaveBeenCalled()
  })

  it('sends an unfinished user to onboarding before showing the app', async () => {
    vi.stubEnv('VITE_ONBOARDING_ENABLED', 'true')
    renderGate('/chat')

    expect(await screen.findByTestId('location')).toHaveTextContent('/onboarding')
  })

  it('shimmers the complete Vestry mark while preparing the workspace', () => {
    vi.stubEnv('VITE_ONBOARDING_ENABLED', 'true')
    vi.mocked(onboardingApi.getState).mockReturnValue(new Promise(() => {}))

    renderGate('/chat')

    expect(screen.getByRole('status', { name: 'Preparing your workspace' })).toBeVisible()
    expect(screen.getByRole('img', { name: 'Vestry is preparing your workspace' })).toHaveAttribute(
      'data-motion',
      'logo-shimmer'
    )
  })

  it('starts onboarding once for a user who has not begun', async () => {
    vi.stubEnv('VITE_ONBOARDING_ENABLED', 'true')
    vi.mocked(onboardingApi.getState).mockResolvedValue({
      ...inProgressState,
      status: 'not_started',
      currentStep: null,
      sessionId: null,
    })
    vi.mocked(onboardingApi.start).mockResolvedValue(inProgressState)

    renderGate('/chat')

    expect(await screen.findByTestId('location')).toHaveTextContent('/onboarding')
    expect(onboardingApi.start).toHaveBeenCalledTimes(1)
  })

  it('lets an unfinished user pause setup for the current browser session', async () => {
    vi.stubEnv('VITE_ONBOARDING_ENABLED', 'true')
    renderGate('/onboarding', <PauseHarness />)

    fireEvent.click(await screen.findByRole('button', { name: 'pause setup' }))

    expect(await screen.findByTestId('location')).toHaveTextContent('/chat')
    fireEvent.click(screen.getByRole('button', { name: 'continue setup' }))
    expect(await screen.findByRole('button', { name: 'pause setup' })).toBeInTheDocument()
  })
})
