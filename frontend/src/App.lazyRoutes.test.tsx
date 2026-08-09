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
vi.mock('@/components/layout/AppLayout', () => ({ [exports.appLayout]: Outlet }))
vi.mock('@/components/layout/SettingsLayout', () => ({ [exports.settingsLayout]: Outlet }))
vi.mock('@/components/ui/sonner', () => ({ [exports.toaster]: () => null }))
vi.mock('@/contexts/UserAuthContext', () => ({
  [exports.userAuthProvider]: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock('@/features/onboarding/OnboardingGate', () => ({ [exports.onboardingGate]: Outlet }))
vi.mock('@/hooks', () => ({ useMarketData: () => ({ marketData: null, marketLoading: false }) }))
vi.mock('@/shared/api/runtime', () => ({ isLocalAppMode: () => true }))
vi.mock('@vercel/analytics/react', () => ({ [exports.analytics]: () => null }))
vi.mock('./pages/GoalsPage', () => ({
  default: () => <div data-testid="goals-route">Goals route</div>,
}))

import App from './App'

describe('App lazy routes', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/goals')
  })

  it('resolves the Goals page default export to a React component', async () => {
    render(<App />)

    expect(await screen.findByTestId('goals-route')).toBeInTheDocument()
  })
})
