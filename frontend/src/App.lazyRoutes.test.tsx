import { render, screen } from '@testing-library/react'
import { Outlet } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const exports = vi.hoisted(() => ({
  analytics: 'Analytics',
  appLayout: 'AppLayout',
  betaFeedbackProvider: 'BetaFeedbackProvider',
  chatStreamProvider: 'ChatStreamProvider',
  desktopMenuBarBridge: 'DesktopMenuBarBridge',
  desktopUpdateProgress: 'DesktopUpdateProgress',
  devProfiler: 'DevProfiler',
  onboardingGate: 'OnboardingGate',
  requireUser: 'RequireUser',
  settingsLayout: 'SettingsLayout',
  toaster: 'Toaster',
  userAuthProvider: 'UserAuthProvider',
  userDataCacheBoundary: 'UserDataCacheBoundary',
}))

vi.mock('@/components/auth/RequireUser', () => ({ [exports.requireUser]: Outlet }))
vi.mock('@/components/auth/UserDataCacheBoundary', () => ({
  [exports.userDataCacheBoundary]: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock('@/components/chat/ChatStreamProvider', () => ({
  [exports.chatStreamProvider]: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock('@/components/desktop/DesktopMenuBarBridge', () => ({
  [exports.desktopMenuBarBridge]: () => null,
}))
vi.mock('@/components/desktop/DesktopUpdateProgress', () => ({
  [exports.desktopUpdateProgress]: () => null,
}))
vi.mock('@/components/dev/PerformanceMonitor', () => ({
  [exports.devProfiler]: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock('@/components/feedback/BetaFeedbackProvider', () => ({
  [exports.betaFeedbackProvider]: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock('@/components/layout/AppLayout', () => ({
  [exports.appLayout]: () => (
    <div data-testid="app-layout">
      <Outlet />
    </div>
  ),
}))
vi.mock('@/components/layout/SettingsLayout', () => ({
  [exports.settingsLayout]: () => (
    <div data-testid="settings-layout">
      <Outlet />
    </div>
  ),
}))
vi.mock('@/components/ui/sonner', () => ({ [exports.toaster]: () => null }))
vi.mock('@/contexts/UserAuthContext', () => ({
  [exports.userAuthProvider]: ({ children }: { children: React.ReactNode }) => children,
  useUserAuth: () => ({
    me: { id: 'user-1', isAdmin: false, timezone: 'Asia/Hong_Kong' },
    status: 'authed',
  }),
}))
vi.mock('@/features/onboarding/OnboardingGate', () => ({ [exports.onboardingGate]: Outlet }))
vi.mock('@/hooks', () => ({ useMarketData: () => ({ marketData: null, marketLoading: false }) }))
vi.mock('@/shared/api/runtime', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/runtime')>()),
  isLocalAppMode: () => true,
}))
vi.mock('@vercel/analytics/react', () => ({ [exports.analytics]: () => null }))
vi.mock('./pages/GoalsPage', () => ({
  default: () => <div data-testid="goals-route">Goals route</div>,
  GoalCreatePage: () => <div data-testid="goal-create-route">Goal create route</div>,
  GoalDetailPage: () => <div data-testid="goal-detail-route">Goal detail route</div>,
}))
vi.mock('@/features/onboarding/OnboardingPage', () => ({
  OnboardingPage: () => <div data-testid="onboarding-route">Onboarding route</div>,
}))
vi.mock('./pages/MemoryManagerPage', () => ({ MemoryManagerPage: () => <div>Memory library</div> }))
vi.mock('./pages/MemorySettingsPage', () => ({
  MemorySettingsPage: () => <div>Memory preferences</div>,
}))

import App from './App'

describe('App lazy routes', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/goals')
  })

  it('opens the memory library in the main app workspace', async () => {
    window.history.replaceState({}, '', '/memory?topic=people/person')
    render(<App />)
    expect(await screen.findByText('Memory library')).toBeInTheDocument()
    expect(screen.getByTestId('app-layout')).toBeInTheDocument()
    expect(screen.queryByTestId('settings-layout')).not.toBeInTheDocument()
  })

  it('opens memory preferences inside the main workspace shell', async () => {
    window.history.replaceState({}, '', '/settings/memory')
    render(<App />)
    expect(await screen.findByText('Memory preferences')).toBeInTheDocument()
    expect(screen.getByTestId('settings-layout')).toBeInTheDocument()
    expect(screen.getByTestId('app-layout')).toContainElement(screen.getByTestId('settings-layout'))
  })

  it('resolves the Goals page default export to a React component', async () => {
    render(<App />)

    expect(await screen.findByTestId('goals-route')).toBeInTheDocument()
    expect(screen.getByTestId('app-layout')).toBeInTheDocument()
  })

  it('resolves the Goal creation page as an independent route', async () => {
    window.history.replaceState({}, '', '/goals/new')

    render(<App />)

    expect(await screen.findByTestId('goal-create-route')).toBeInTheDocument()
    expect(screen.getByTestId('app-layout')).toBeInTheDocument()
  })

  it('renders onboarding directly without the application layout shell', async () => {
    window.history.replaceState({}, '', '/onboarding')

    render(<App />)

    expect(await screen.findByTestId('onboarding-route')).toBeInTheDocument()
    expect(screen.queryByTestId('app-layout')).not.toBeInTheDocument()
  })
})
