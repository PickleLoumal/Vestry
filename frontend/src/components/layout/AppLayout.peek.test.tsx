import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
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
  it('places account identity, search, and Add transaction in the sidebar header', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/quant']}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/quant" element={<div>Overview route</div>} />
              <Route path="/settings/profile" element={<div>Profile route</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const header = container.querySelector('[data-sidebar-account-header]')
    expect(header).not.toBeNull()
    expect(header).toContainElement(
      screen.getByRole('button', { name: 'Account menu (Vestry Demo)' })
    )
    expect(header).toContainElement(screen.getByRole('button', { name: 'Search Vestry' }))
    const addTransaction = screen.getByRole('link', { name: 'Add transaction' })
    expect(header).toContainElement(addTransaction)
    expect(addTransaction).toHaveAttribute('href', '/transactions?new=1')
    expect(addTransaction).toHaveClass('border', 'bg-white', 'shadow-[0_1px_2px_rgba(0,0,0,0.04)]')
    expect(header).not.toContainElement(screen.getByRole('button', { name: 'Help' }))
    const help = screen.getByRole('button', { name: 'Help' })
    expect(help).toHaveClass('size-7', 'text-zinc-400/70')
    expect(help).not.toHaveClass('hover:bg-zinc-200/30')
    expect(help.parentElement).toHaveClass('absolute', 'right-2', 'bottom-2')
    expect(help.parentElement).not.toHaveClass('min-h-11')
    const newChat = screen.getByRole('link', { name: 'New chat' })
    const automations = screen.getByRole('link', { name: 'Automations' })
    expect(newChat).toHaveAttribute('href', '/chat?new=1')
    expect(newChat.compareDocumentPosition(automations)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)

    fireEvent.click(screen.getByRole('button', { name: 'Account menu (Vestry Demo)' }))
    expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute(
      'href',
      '/settings/profile'
    )
  })

  it('keeps the collapsed sidebar closed when Cmd+K opens global search', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat']}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/chat" element={<div>Chat route</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'Collapse sidebar' })[0])
    fireEvent.keyDown(window, { key: 'k', metaKey: true })

    expect(screen.getByPlaceholderText('Search Vestry')).toBeInTheDocument()
    const activationStrip = container.querySelector<HTMLElement>('[data-app-sidebar-peek-trigger]')
    if (!activationStrip) throw new Error('Expected the sidebar peek activation strip')
    fireEvent.pointerEnter(activationStrip)
    expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
      'aria-hidden',
      'true'
    )

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    fireEvent.pointerEnter(activationStrip)
    expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
      'aria-hidden',
      'false'
    )
  })

  it('dims behind the left-edge activation strip without blocking it', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat']}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/chat" element={<div>Chat route</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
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
