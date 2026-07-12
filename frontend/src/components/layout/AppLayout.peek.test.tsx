import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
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
    },
    logout: vi.fn(),
    status: 'authenticated',
  }),
}))

vi.mock('@/features/automations/hooks', () => ({
  useUnreadAutomationRuns: () => ({ data: [] }),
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

describe('AppLayout desktop sidebar peek', () => {
  it('keeps the backdrop outside the left-edge activation strip', () => {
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
    expect(backdrop).not.toBeNull()
    expect(backdrop?.style.left).toBe('12px')
    expect(backdrop).not.toHaveClass('inset-0')
  })
})
