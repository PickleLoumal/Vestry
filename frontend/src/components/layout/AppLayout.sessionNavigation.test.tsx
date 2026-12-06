import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render as renderView, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, Outlet, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'

vi.mock('@/components/welcome/LeviathanHero', () => ({ WebGLHero: () => null }))
vi.mock('@/components/welcome/LiquidGlassSurface', () => ({ LiquidGlassSurface: () => null }))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      authenticated: true,
      id: 'user-1',
      username: 'jiajun',
      displayName: 'JIAJUN',
      isAdmin: false,
      timezone: 'Asia/Hong_Kong',
    },
    status: 'authed',
  }),
}))

vi.mock('@/hooks/useDreamProfile', () => ({
  useDreamProfileStatus: () => ({ data: null }),
}))

vi.mock('@/features/automations/hooks', () => ({
  useUnreadAutomationRunCount: () => ({ data: { count: 0, by_automation: {} } }),
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: [] } }),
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
    ordinaryHeader,
    ordinaryListCollapsed,
  }: {
    currentSessionId: string
    onSessionSelect: (sessionId: string) => void
    ordinaryHeader?: ReactNode
    ordinaryListCollapsed?: boolean
  }) => (
    <div>
      {ordinaryHeader}
      <div hidden={ordinaryListCollapsed}>
        <output data-testid="active-session">{currentSessionId || 'none'}</output>
        <button type="button" onClick={() => onSessionSelect('tokyo-session')}>
          Tokyo Trip Budget Check
        </button>
      </div>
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

vi.mock('@/components/layout/AppGlobalSearch', () => ({
  // biome-ignore lint/style/useNamingConvention: mock keys must match module exports.
  AppGlobalSearch: () => null,
}))

function RouteProbe() {
  const location = useLocation()
  return <output data-testid="route">{`${location.pathname}${location.search}`}</output>
}

function render(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderView(ui, { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> })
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
    window.localStorage.setItem('vestry_first_entry_welcome_v1:user-1', '1')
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

    const newChat = screen.getByRole('button', { name: 'Start new chat session' })
    expect(newChat).toHaveClass('opacity-0', 'group-hover/chat-list:opacity-100')
    fireEvent.click(newChat)

    expect(screen.getByTestId('route').textContent).toMatch(/^\/chat\?session=[^&]+&fresh=1$/)
  })

  it('keeps chat controls in the Chats header and collapses the chat list', () => {
    window.localStorage.setItem('vestry_first_entry_welcome_v1:user-1', '1')
    render(
      <MemoryRouter initialEntries={['/subscriptions']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/subscriptions" element={<div>Subscriptions</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    const controls = screen.getByRole('button', { name: 'Chat list group and filter' })
    expect(controls.closest('[data-chat-list-header]')).not.toBeNull()
    expect(controls).toHaveClass('opacity-0', 'bg-transparent', 'hover:bg-transparent')

    fireEvent.click(controls)
    expect(screen.getByText('Group')).toBeInTheDocument()
    expect(screen.getByText('Date range')).toBeInTheDocument()
    expect(screen.getByText('Group')).toHaveClass('mb-1')
    expect(screen.getByText('Date range')).toHaveClass('mb-1')
    const tagSectionHeading = screen.getAllByText('Tag').find((node) => node.tagName === 'P')
    expect(tagSectionHeading).toHaveClass('mb-1')

    const popover = screen.getByText('Group').closest('[data-state="open"]')
    expect(popover).toHaveClass('w-[174px]', 'rounded-[14px]', 'px-3', 'pt-2', 'pb-1')
    const separators = popover?.querySelectorAll('.h-px') ?? []
    expect(separators).toHaveLength(2)
    for (const separator of separators) {
      expect(separator).toHaveClass('mt-2', 'mb-2.5')
    }
    const selectedDate = screen.getByRole('button', { name: 'Date', pressed: true })
    expect(selectedDate).toHaveClass(
      '-mx-2',
      'h-7',
      'w-[calc(100%+1rem)]',
      'rounded-[10px]',
      'px-2',
      'text-[13px]'
    )
    const selectedDateCheck = selectedDate.querySelector('svg')
    expect(selectedDateCheck?.parentElement).toHaveClass('w-3.5')
    expect(selectedDateCheck).toHaveAttribute('width', '14')
    expect(selectedDateCheck).toHaveAttribute('height', '14')
    expect(selectedDateCheck?.querySelector('path')).toHaveAttribute(
      'd',
      'M2 8.5L6.25 13.25L15.5 3.25'
    )
    expect(selectedDateCheck?.parentElement).toContainElement(selectedDateCheck)

    fireEvent.click(screen.getByRole('button', { name: 'None' }))
    expect(controls).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Date range')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Collapse chats' }))
    expect(screen.getByRole('button', { name: 'Expand chats' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    expect(screen.getByTestId('active-session')).not.toBeVisible()

    fireEvent.click(screen.getByRole('button', { name: 'Expand chats' }))
    expect(screen.getByTestId('active-session')).toBeVisible()
  })

  it('places Memory below Plugins and opens it in the main workspace', () => {
    window.localStorage.setItem('vestry_first_entry_welcome_v1:user-1', '1')
    render(
      <MemoryRouter initialEntries={['/subscriptions']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/subscriptions" element={<div>Subscriptions</div>} />
            <Route path="/memory" element={<div>Memory workspace</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByRole('link', { name: 'Budgeting' })).toHaveAttribute('href', '/budgeting')
    expect(screen.getByRole('link', { name: 'Categories' })).toHaveAttribute('href', '/categories')
    const memory = screen.getByRole('link', { name: 'Memory' })
    expect(memory).toHaveAttribute('href', '/memory')
    expect(memory.closest('li')?.previousElementSibling).toContainElement(
      screen.getByRole('link', { name: 'Plugins' })
    )
    fireEvent.click(memory)
    expect(memory).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('tab', { name: 'Memory' })).toBeInTheDocument()
    expect(screen.getByText('Memory workspace')).toBeInTheDocument()
  })

  it('requires the two welcome steps before remembering completion', async () => {
    const user = userEvent.setup()
    const firstRender = render(
      <MemoryRouter initialEntries={['/subscriptions']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/subscriptions" element={<div>Subscriptions</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByRole('dialog', { name: /Leviathanvestry/ })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Continue' })).toHaveAttribute(
      'data-welcome-button',
      'transparent'
    )
    await user.click(document.querySelector('.siri-welcome-overlay') as HTMLElement)
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog', { name: /Leviathanvestry/ })).toBeVisible()
    expect(window.localStorage.getItem('vestry_first_entry_welcome_v1:user-1')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(
      screen.getByText('Your money is personal. Your data stays in your control.')
    ).toBeVisible()
    await user.click(document.querySelector('.siri-welcome-overlay') as HTMLElement)
    await user.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: 'Get Started' })).toBeVisible()
    expect(window.localStorage.getItem('vestry_first_entry_welcome_v1:user-1')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Continue' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Get Started' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(window.localStorage.getItem('vestry_first_entry_welcome_v1:user-1')).toBe('1')

    firstRender.unmount()
    render(
      <MemoryRouter initialEntries={['/subscriptions']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/subscriptions" element={<div>Subscriptions</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
