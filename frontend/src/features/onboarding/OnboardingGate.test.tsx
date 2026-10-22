import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingGate } from './OnboardingGate'
import { onboardingApi } from './api'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'user-1' } }),
}))
vi.mock('./api', () => ({
  onboardingApi: { getState: vi.fn(), start: vi.fn() },
}))

const inProgressState = {
  status: 'in_progress' as const,
  currentStep: 'source' as const,
  version: 1,
  draft: {},
  createdAt: null,
  updatedAt: null,
  completedAt: null,
  completionEntityIdsByType: {},
  initialHealthSnapshot: null,
}

function Location() {
  return <div data-testid="location">{useLocation().pathname}</div>
}

function renderGate(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<OnboardingGate />}>
            <Route path="/chat" element={<Location />} />
            <Route path="/onboarding" element={<Location />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('OnboardingGate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    const values = new Map<string, string>()
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (key: string) => values.get(key) ?? null,
        setItem: (key: string, value: string) => values.set(key, value),
        removeItem: (key: string) => values.delete(key),
      },
    })
  })

  it('forces unfinished users into the production onboarding route', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue(inProgressState)
    renderGate('/chat')
    expect(await screen.findByTestId('location')).toHaveTextContent('/onboarding')
  })

  it('keeps completed users out of onboarding', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue({
      ...inProgressState,
      status: 'completed',
      currentStep: null,
    })
    renderGate('/onboarding')
    expect(await screen.findByTestId('location')).toHaveTextContent('/chat')
  })

  it('keeps the completed onboarding route visible until entry is acknowledged', async () => {
    window.localStorage.setItem('vestry_onboarding_completion_pending:user-1', '1')
    vi.mocked(onboardingApi.getState).mockResolvedValue({
      ...inProgressState,
      status: 'completed',
      currentStep: null,
    })

    renderGate('/onboarding')

    expect(await screen.findByTestId('location')).toHaveTextContent('/onboarding')
  })

  it('creates a clean form draft for a user with no onboarding row', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue({
      ...inProgressState,
      status: 'not_started',
      currentStep: 'profile-setup',
      version: 0,
    })
    vi.mocked(onboardingApi.start).mockResolvedValue(inProgressState)
    renderGate('/chat')

    await waitFor(() => expect(onboardingApi.start).toHaveBeenCalledTimes(1))
    expect(await screen.findByTestId('location')).toHaveTextContent('/onboarding')
  })
  it('shows the existing error when starting the workspace fails', async () => {
    vi.mocked(onboardingApi.getState).mockResolvedValue({
      ...inProgressState,
      status: 'not_started',
      version: 0,
    })
    vi.mocked(onboardingApi.start).mockRejectedValue(new Error('controlled failure'))
    renderGate('/chat')
    expect(
      await screen.findByText('We could not load your setup. Refresh to try again.')
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Preparing your workspace')).not.toBeInTheDocument()
    expect(onboardingApi.start).toHaveBeenCalledTimes(1)
  })

  it('shows the existing error when workspace state cannot be read', async () => {
    vi.mocked(onboardingApi.getState).mockRejectedValue(new Error('controlled failure'))
    renderGate('/chat')
    expect(
      await screen.findByText('We could not load your setup. Refresh to try again.')
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Preparing your workspace')).not.toBeInTheDocument()
    expect(onboardingApi.start).not.toHaveBeenCalled()
  })
})
