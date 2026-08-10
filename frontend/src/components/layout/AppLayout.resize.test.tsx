import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      id: 'user-1',
      username: 'jiajun',
      displayName: 'JIAJUN',
      isAdmin: false,
      timezone: 'Asia/Hong_Kong',
    },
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
  CHAT_SESSION_TAG_FILTERS: [],
  ChatSessionSidebar: () => <div data-testid="chat-session-sidebar" />,
}))

vi.mock('@/shared/api/runtime', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/runtime')>()),
  isLocalAppMode: () => false,
}))

vi.mock('@/components/layout/AppLayoutSpendToolbar', () => ({
  AppLayoutSpendToolbar: () => <div data-testid="app-layout-spend-toolbar" />,
}))

vi.mock('@/components/layout/AppGlobalSearch', () => ({
  AppGlobalSearch: () => null,
}))

vi.mock('@/components/dev/PerformanceMonitor', () => ({
  PerformanceMonitor: () => null,
}))

let routeRenderCount = 0

function RouteProbe() {
  routeRenderCount += 1
  return <div>Resize route</div>
}

describe('AppLayout sidebar resize', () => {
  beforeEach(() => {
    routeRenderCount = 0
    window.localStorage.clear()
  })

  it('uses the Codex resize lifecycle without re-rendering the active route', () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/chat" element={<RouteProbe />} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    const sidebar = container.querySelector<HTMLElement>('[data-app-sidebar]')
    expect(sidebar).not.toBeNull()
    const resizeHandle = screen.getByRole('separator')
    expect(resizeHandle).toHaveAttribute('aria-orientation', 'vertical')
    expect(resizeHandle).toHaveClass('w-4', 'translate-x-2')

    fireEvent.pointerDown(resizeHandle, {
      button: 0,
      clientX: 248,
    })

    expect(routeRenderCount).toBe(1)
    expect(document.documentElement).toHaveAttribute('data-app-sidebar-resizing', 'true')

    fireEvent.pointerMove(window, { clientX: 280 })
    fireEvent.pointerMove(window, { clientX: 296 })
    fireEvent.pointerMove(window, { clientX: 310 })

    expect(sidebar?.style.getPropertyValue('--app-sidebar-width')).toBe('337px')
    expect(routeRenderCount).toBe(1)

    fireEvent.pointerMove(window, { clientX: 312 })
    expect(sidebar?.style.getPropertyValue('--app-sidebar-width')).toBe('339px')

    fireEvent.pointerUp(window, { clientX: 312 })
    expect(routeRenderCount).toBe(1)
    expect(document.documentElement).not.toHaveAttribute('data-app-sidebar-resizing')
    expect(window.localStorage.getItem('sidebar-width')).toBe('339')

    fireEvent.click(resizeHandle, { detail: 2 })
    expect(sidebar?.style.getPropertyValue('--app-sidebar-width')).toBe('275px')
    expect(window.localStorage.getItem('sidebar-width')).toBe('275')
  })

  it('promotes the spend summary to the full desktop toolbar width', () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/chat" element={<RouteProbe />} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByTestId('app-layout-spend-toolbar')).toBeInTheDocument()
    expect(container.querySelector('[data-app-toolbar-spacer]')).not.toBeInTheDocument()
  })
})
