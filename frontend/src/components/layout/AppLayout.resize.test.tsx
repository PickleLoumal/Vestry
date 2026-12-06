import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { markFirstEntryWelcomeSeen } from '@/shared/userStorage'
import { fireEvent, render as renderView, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'
import { APP_LAYOUT_SURFACE_CLASS } from './appLayoutSurface'

const runtimeState = vi.hoisted(() => ({ localAppMode: false }))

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
  useUnreadAutomationRunCount: () => ({ data: { count: 0, by_automation: {} } }),
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: [] } }),
}))

vi.mock('@/components/transactions/TransactionEditorDialog', () => ({
  TransactionEditorDialog: () => null,
}))

vi.mock('@/hooks/useDreamProfile', () => ({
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
  isLocalAppMode: () => runtimeState.localAppMode,
}))

vi.mock('@/components/layout/AppLayoutSpendToolbar', () => ({
  AppLayoutSpendToolbar: ({ className }: { className?: string }) => (
    <div data-testid="app-layout-spend-toolbar" className={className} />
  ),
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

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-probe">{`${location.pathname}${location.search}`}</div>
}

function render(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderView(ui, { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> })
}

describe('AppLayout sidebar resize', () => {
  beforeEach(() => {
    const storage = new Map<string, string>()
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        clear: () => storage.clear(),
        getItem: (key: string) => storage.get(key) ?? null,
        removeItem: (key: string) => storage.delete(key),
        setItem: (key: string, value: string) => storage.set(key, String(value)),
      },
    })
    routeRenderCount = 0
    runtimeState.localAppMode = false
    window.localStorage.clear()
    markFirstEntryWelcomeSeen('user-1')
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

    const appShell = container.querySelector<HTMLElement>('[data-app-shell]')
    expect(appShell).not.toBeNull()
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

    expect(appShell?.style.getPropertyValue('--app-sidebar-width')).toBe('337px')
    expect(routeRenderCount).toBe(1)

    fireEvent.pointerMove(window, { clientX: 312 })
    expect(appShell?.style.getPropertyValue('--app-sidebar-width')).toBe('339px')

    fireEvent.pointerUp(window, { clientX: 312 })
    expect(routeRenderCount).toBe(1)
    expect(document.documentElement).not.toHaveAttribute('data-app-sidebar-resizing')
    expect(window.localStorage.getItem('sidebar-width')).toBe('339')

    fireEvent.click(resizeHandle, { detail: 2 })
    expect(appShell?.style.getPropertyValue('--app-sidebar-width')).toBe('275px')
    expect(window.localStorage.getItem('sidebar-width')).toBe('275')
  })

  it('resizes the floating sidebar without pinning it open', async () => {
    runtimeState.localAppMode = true
    const { container } = render(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/chat" element={<RouteProbe />} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'Collapse sidebar' })[0])
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek-layer]')).not.toBeNull()
    })
    fireEvent.pointerMove(window, { clientX: 100 })
    fireEvent.pointerMove(window, { clientX: 4 })

    const layer = container.querySelector<HTMLElement>('[data-app-sidebar-peek-layer]')
    const appShell = container.querySelector<HTMLElement>('[data-app-shell]')
    const resizeHandle = layer?.querySelector<HTMLElement>('[role="separator"]')
    expect(layer).toHaveAttribute('aria-hidden', 'false')
    expect(resizeHandle).not.toBeNull()

    if (!resizeHandle) throw new Error('Expected the floating sidebar resize handle')
    fireEvent.pointerDown(resizeHandle, { button: 0, clientX: 275 })
    fireEvent.pointerMove(window, { clientX: 307 })
    expect(appShell?.style.getPropertyValue('--app-sidebar-width')).toBe('307px')

    fireEvent.pointerUp(window, { clientX: 307 })
    expect(window.localStorage.getItem('sidebar-width')).toBe('307')
    expect(screen.getAllByRole('button', { name: 'Expand sidebar' }).length).toBeGreaterThan(0)
  })

  it('springs through the collapse threshold instead of snapping the docked width to zero', () => {
    runtimeState.localAppMode = true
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
    const appShell = container.querySelector<HTMLElement>('[data-app-shell]')
    const resizeHandle = screen.getByRole('separator')
    expect(sidebar?.style.width).toBe('275px')

    fireEvent.pointerDown(resizeHandle, { button: 0, clientX: 275 })
    fireEvent.pointerMove(window, { clientX: 110 })

    expect(screen.getAllByRole('button', { name: 'Expand sidebar' }).length).toBeGreaterThan(0)
    expect(sidebar?.style.width).not.toBe('0px')
    expect(appShell?.style.getPropertyValue('--app-sidebar-width')).toBe('275px')

    fireEvent.pointerMove(window, { clientX: 200 })
    expect(screen.getAllByRole('button', { name: 'Collapse sidebar' }).length).toBeGreaterThan(0)
    expect(appShell?.style.getPropertyValue('--app-sidebar-width')).toBe('240px')

    fireEvent.pointerUp(window, { clientX: 200 })
    expect(window.localStorage.getItem('sidebar-width')).toBe('240')
  })

  it('right-aligns the spend summary at its intrinsic width', () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/chat" element={<RouteProbe />} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByTestId('app-layout-spend-toolbar')).toHaveClass(
      'ml-auto',
      'w-fit',
      'max-w-full',
      'flex-none'
    )
    expect(screen.getByTestId('app-layout-spend-toolbar')).not.toHaveClass('flex-1')
    expect(container.querySelector('[data-app-toolbar-spacer]')).not.toBeInTheDocument()
  })

  it('makes the Electron titlebar draggable outside exact interactive controls', () => {
    runtimeState.localAppMode = true
    const { container } = render(
      <MemoryRouter initialEntries={['/overview']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/overview" element={<LocationProbe />} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    const dragSurfaces = container.querySelectorAll('[data-electron-titlebar-drag-surface]')
    expect(dragSurfaces).toHaveLength(3)
    for (const surface of dragSurfaces) {
      expect(surface).toHaveClass('electron-drag-region', 'pointer-events-auto')
      expect(surface).not.toHaveClass('pointer-events-none')
    }

    const leftDragSurfaces = container.querySelectorAll(
      '[data-electron-titlebar-left-drag-surface]'
    )
    expect(leftDragSurfaces).toHaveLength(3)
    expect(
      container.querySelector('[data-electron-titlebar-left-drag-surface="leading"]')
    ).toHaveStyle({ width: '84px' })
    expect(
      container.querySelector('[data-electron-titlebar-left-drag-surface="between-controls"]')
    ).toHaveStyle({ left: '116px', width: '12px' })
    expect(
      container.querySelector('[data-electron-titlebar-left-drag-surface="trailing"]')
    ).toHaveStyle({ left: '194px', minWidth: '8px' })
    expect(container.querySelector('.electron-drag-region.absolute.inset-0')).toBeNull()
    expect(container.querySelector('[data-app-shell-workspace-toolbar]')).not.toHaveClass(
      'electron-drag-region'
    )
    expect(container.querySelector('[data-electron-toolbar-drag-gap]')).toHaveClass(
      'electron-drag-region'
    )

    expect(container.querySelector('[data-workspace-tab-strip]')).toHaveClass(
      'electron-drag-region'
    )
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveClass('electron-no-drag')
    expect(screen.getByRole('button', { name: 'New workspace tab' })).toHaveClass(
      'electron-no-drag'
    )
    const sidebarTrigger = container.querySelector('[data-app-shell-sidebar-trigger]')
    expect(sidebarTrigger).toHaveClass('electron-no-drag')
    expect(sidebarTrigger?.closest('.electron-drag-region')).toBeNull()
    expect(screen.getByRole('button', { name: 'Go back' })).toHaveClass('electron-no-drag')
    expect(screen.getByRole('button', { name: 'Go forward' })).toHaveClass('electron-no-drag')
    expect(screen.getByTestId('app-layout-spend-toolbar')).toHaveClass('electron-drag-region')
    expect(screen.getByTestId('app-layout-spend-toolbar')).not.toHaveClass('electron-no-drag')
  })

  it('keeps new chat tabs distinct, switchable, and closable', async () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/overview']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/overview" element={<LocationProbe />} />
            <Route path="/accounts" element={<LocationProbe />} />
            <Route path="/chat" element={<LocationProbe />} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getAllByRole('tab')).toHaveLength(1)
    const overviewTab = screen.getByRole('tab', { name: 'Overview' })
    expect(overviewTab).toHaveAttribute('aria-selected', 'true')
    expect(overviewTab).toHaveClass('h-[34px]', ...APP_LAYOUT_SURFACE_CLASS.split(' '))
    expect(screen.getByRole('tabpanel')).toHaveClass(...APP_LAYOUT_SURFACE_CLASS.split(' '))

    fireEvent.click(screen.getByRole('link', { name: 'Accounts' }))
    expect(screen.getByTestId('location-probe')).toHaveTextContent('/accounts')
    expect(screen.getAllByRole('tab')).toHaveLength(1)
    expect(screen.getByRole('tab', { name: 'Accounts' })).toHaveAttribute('aria-selected', 'true')

    fireEvent.click(screen.getByRole('button', { name: 'New workspace tab' }))
    const newChatHref = screen.getByTestId('location-probe').textContent ?? ''
    expect(newChatHref).toMatch(/^\/chat\?session=[^&]+&fresh=1$/)
    expect(screen.getAllByRole('tab')).toHaveLength(2)
    expect(screen.getByRole('tab', { name: 'New chat' })).toHaveAttribute('aria-selected', 'true')

    fireEvent.click(screen.getByRole('tab', { name: 'Accounts' }))
    expect(screen.getByTestId('location-probe')).toHaveTextContent('/accounts')
    expect(screen.getByRole('tab', { name: 'Accounts' })).toHaveAttribute('aria-selected', 'true')

    fireEvent.click(screen.getByRole('tab', { name: 'New chat' }))
    expect(screen.getByTestId('location-probe')).toHaveTextContent(newChatHref)

    fireEvent.click(screen.getByRole('button', { name: 'Close New chat tab' }))
    expect(screen.getAllByRole('tab')).toHaveLength(1)
    expect(screen.getByRole('tab', { name: 'Accounts' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('location-probe')).toHaveTextContent('/accounts')

    fireEvent.click(screen.getByRole('link', { name: 'Overview' }))
    expect(screen.getByTestId('location-probe')).toHaveTextContent('/overview')
    expect(screen.getAllByRole('tab')).toHaveLength(1)
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() => expect(container.querySelectorAll('[data-workspace-tab]')).toHaveLength(1))
  })
})
