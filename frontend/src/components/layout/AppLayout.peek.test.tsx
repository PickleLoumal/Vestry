import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      authenticated: true,
      id: 'demo-user',
      username: 'demo',
      displayName: 'Vestry Demo',
      isAdmin: false,
      timezone: 'Asia/Hong_Kong',
    },
    logout: vi.fn(),
    status: 'authenticated',
  }),
}))

vi.mock('@/features/automations/hooks', () => ({
  useUnreadAutomationRunCount: () => ({ data: 0, dataUpdatedAt: 0 }),
}))

vi.mock('@/hooks/useCuratedMemory', () => ({
  useDreamProfileStatus: () => ({ data: null }),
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
  ChatSessionSidebar: () => <div data-testid="chat-session-sidebar" />,
}))

vi.mock('@/shared/api/runtime', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/runtime')>()),
  isLocalAppMode: () => true,
}))

vi.mock('@/components/layout/AppLayoutSpendToolbar', () => ({
  // biome-ignore lint/style/useNamingConvention: mock keys must match module exports.
  AppLayoutSpendToolbar: () => null,
}))

vi.mock('@/components/dev/PerformanceMonitor', () => ({
  // biome-ignore lint/style/useNamingConvention: mock keys must match module exports.
  PerformanceMonitor: () => null,
}))

describe('AppLayout desktop sidebar peek', () => {
  it('dims behind the left-edge activation strip without blocking it', () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/chat" element={<div>Chat route</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'Collapse sidebar' })[0])

    const backdrop = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Dismiss navigation"]'
    )
    const activationStrip = container.querySelector<HTMLElement>('[data-app-sidebar-peek-trigger]')

    expect(backdrop).not.toBeNull()
    expect(activationStrip).not.toBeNull()
    if (!activationStrip) throw new Error('Expected the sidebar peek activation strip')

    fireEvent.pointerEnter(activationStrip)

    expect(backdrop).toHaveClass('opacity-100')
    expect(backdrop).toHaveClass('inset-0', 'z-[245]')
    expect(activationStrip?.style.width).toBe('12px')
    expect(activationStrip).toHaveClass('z-[246]')
  })
})
