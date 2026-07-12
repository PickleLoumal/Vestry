import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { id: 'user-1', username: 'jiajun', displayName: 'JIAJUN', isAdmin: false },
  }),
}))

vi.mock('@/features/automations/hooks', () => ({
  useUnreadAutomationRuns: () => ({ data: [], dataUpdatedAt: 0 }),
}))

vi.mock('@/hooks/useLocalDateKey', () => ({
  useLocalDateKey: () => '2026-07-12',
  formatLongLocalDateKey: () => 'July 12, 2026',
}))

vi.mock('@/pages/ChatPage/useEnvironmentContext', () => ({
  useEnvironmentContext: () => ({ city: null, temperature: null, weatherCode: null }),
}))

vi.mock('@/pages/ChatPage/ChatSessionSidebar', () => ({
  // biome-ignore lint/style/useNamingConvention: mock keys must match module exports.
  CHAT_SESSION_TAG_FILTERS: [],
  // biome-ignore lint/style/useNamingConvention: mock keys must match module exports.
  ChatSessionSidebar: ({
    currentSessionId,
    onSessionSelect,
  }: {
    currentSessionId: string
    onSessionSelect: (sessionId: string) => void
  }) => (
    <div>
      <output data-testid="active-session">{currentSessionId || 'none'}</output>
      <button type="button" onClick={() => onSessionSelect('tokyo-session')}>
        Tokyo Trip Budget Check
      </button>
    </div>
  ),
}))

vi.mock('@/shared/api/runtime', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/runtime')>()),
  isLocalAppMode: () => false,
}))

vi.mock('@/components/layout/AppLayoutSpendToolbar', () => ({
  // biome-ignore lint/style/useNamingConvention: mock keys must match module exports.
  AppLayoutSpendToolbar: () => null,
}))

function RouteProbe() {
  const location = useLocation()
  return <output data-testid="route">{`${location.pathname}${location.search}`}</output>
}

describe('AppLayout chat session navigation', () => {
  beforeEach(() => {
    const storage = new Map([['vestry_active_session', 'stale-dream-session']])
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => storage.set(key, value),
      },
    })
  })

  it('uses the clicked session as an explicit deep link from a product page', () => {
    render(
      <MemoryRouter initialEntries={['/subscriptions']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route
              element={
                <>
                  <RouteProbe />
                  <Outlet />
                </>
              }
            >
              <Route path="/subscriptions" element={<div>Subscriptions</div>} />
              <Route path="/chat" element={<div>Chat</div>} />
            </Route>
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByTestId('active-session')).toHaveTextContent('none')

    fireEvent.click(screen.getByRole('button', { name: 'Tokyo Trip Budget Check' }))

    expect(screen.getByTestId('route')).toHaveTextContent('/chat?session=tokyo-session')
  })
})
