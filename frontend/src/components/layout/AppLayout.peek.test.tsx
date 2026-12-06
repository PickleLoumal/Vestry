import { AccountFavoriteButton } from '@/components/accounts/AccountFavoriteButton'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import { markFirstEntryWelcomeSeen } from '@/shared/userStorage'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
  useUnreadAutomationRunCount: () => ({ data: { count: 0, by_automation: {} } }),
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: [] } }),
}))

vi.mock('@/components/transactions/TransactionEditorDialog', () => ({
  // biome-ignore lint/style/useNamingConvention: mock key must match the component export.
  TransactionEditorDialog: ({ open }: { open: boolean }) =>
    open ? <div data-testid="transaction-editor-dialog" /> : null,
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
  beforeEach(() => {
    markFirstEntryWelcomeSeen('demo-user')
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('gives a favorite sole selection and restores Accounts when it is removed or archived', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
    const account = { id: 'selection-card', name: 'Selection card', type: 'asset', currency_code: 'HKD', card_network: 'generic' }
    const accountsKey = getListAccountsAccountsGetQueryKey()
    queryClient.setQueryData(accountsKey, { data: [account] })
    const { container, unmount } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/accounts/selection-card']}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/accounts/:id" element={<AccountFavoriteButton accountId="selection-card" />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )
    const accounts = screen.getByRole('link', { name: 'Accounts' })
    const selected = () => container.querySelectorAll('[data-sidebar-destination][aria-current="page"]')
    expect(accounts).toHaveAttribute('aria-current', 'page')
    fireEvent.click(screen.getByRole('button', { name: 'Add account to favorites' }))
    expect(screen.getByRole('link', { name: 'Selection card' })).toHaveAttribute('aria-current', 'page')
    expect(accounts).not.toHaveAttribute('aria-current')
    expect(selected()).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Remove account from favorites' }))
    expect(accounts).toHaveAttribute('aria-current', 'page')
    expect(selected()).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Add account to favorites' }))
    act(() => queryClient.setQueryData(accountsKey, { data: [{ ...account, archived_at: '2026-10-17T00:00:00Z' }] }))
    await waitFor(() => expect(accounts).toHaveAttribute('aria-current', 'page'))
    expect(selected()).toHaveLength(1)
    unmount()
    queryClient.clear()
  })

  it('places account identity, search, and Add transaction in the sidebar header', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const usageKey = ['ai-usage', 'tokens', 'demo-user', '2026-07-01', '2026-07-12', 'Asia/Hong_Kong']
    queryClient.setQueryData(usageKey, {
      total_tokens: 300_000_000,
      monthly_token_limit: 2_000_000_000,
    })
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/overview']}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/overview" element={<div>Overview route</div>} />
              <Route path="/settings/profile" element={<div>Profile route</div>} />
              <Route path="/settings/plan-usage" element={<div>Usage route</div>} />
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
    const addTransaction = screen.getByRole('button', { name: 'Add transaction' })
    expect(header).toContainElement(addTransaction)
    fireEvent.click(addTransaction)
    expect(screen.getByTestId('transaction-editor-dialog')).toBeInTheDocument()
    expect(screen.getByText('Overview route')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Help' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Usage/ })).not.toBeInTheDocument()
    expect(queryClient.getQueryCache().find({ queryKey: usageKey })?.getObserversCount()).toBe(1)
    const newChat = screen.getByRole('link', { name: 'New chat' })
    const automations = screen.getByRole('link', { name: 'Automations' })
    expect(newChat).toHaveAttribute('href', '/chat?new=1')
    expect(newChat.compareDocumentPosition(automations)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)

    fireEvent.click(screen.getByRole('button', { name: 'Account menu (Vestry Demo)' }))
    expect(screen.queryByRole('link', { name: 'Profile (Vestry Demo)' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^Usage/ })).toHaveTextContent('85% left')
    expect(screen.getByRole('link', { name: /^Usage/ })).toHaveAttribute(
      'href',
      '/settings/plan-usage'
    )
    expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute(
      'href',
      '/settings/profile'
    )
    expect(
      within(screen.getByRole('link', { name: 'Settings' })).getByText('⌘,')
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Contact us' })).not.toBeInTheDocument()
    fireEvent.mouseEnter(screen.getByRole('button', { name: /Appearance/ }))
    expect(screen.getByLabelText('Appearance options')).toBeInTheDocument()
    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Help' }))
    expect(screen.queryByLabelText('Appearance options')).not.toBeInTheDocument()
    const help = screen.getByLabelText('Help options')
    for (const name of ['Full changelog', 'Docs', 'Contact us', 'Privacy policy']) {
      expect(within(help).getByRole('button', { name })).toBeInTheDocument()
    }
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    fireEvent.click(within(help).getByRole('button', { name: 'Full changelog' }))
    expect(open).toHaveBeenCalledWith(
      'https://vestry-changelog.vercel.app/changelog',
      '_blank',
      'noopener,noreferrer'
    )
    expect(screen.getByText('Overview route')).toBeInTheDocument()
    expect(screen.queryByLabelText('Help options')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Account menu (Vestry Demo)' }))
    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Help' }))
    fireEvent.click(
      within(screen.getByLabelText('Help options')).getByRole('button', { name: 'Privacy policy' })
    )
    expect(open).toHaveBeenCalledWith(
      'https://vestry-docs.vercel.app/docs/privacy/privacy-policy',
      '_blank',
      'noopener,noreferrer'
    )
    expect(screen.queryByLabelText('Help options')).not.toBeInTheDocument()
    open.mockRestore()
    fireEvent.click(screen.getByRole('button', { name: 'Account menu (Vestry Demo)' }))
    const shell = container.querySelector('[data-app-shell]')
    const sidebar = container.querySelector('[data-app-sidebar]')
    fireEvent.click(screen.getByRole('link', { name: 'Settings' }))
    expect(screen.getByRole('tab', { name: 'Profile', selected: true })).toBeInTheDocument()
    expect(container.querySelector('[data-app-shell]')).toBe(shell)
    expect(container.querySelector('[data-app-sidebar]')).toBe(sidebar)
    expect(screen.getByText('Profile route')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Usage/ })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('link', { name: 'Plan & usage' }))
    expect(screen.getByRole('tab', { name: 'Plan & usage', selected: true })).toBeInTheDocument()
    expect(screen.getByText('Usage route')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Profile (Vestry Demo)' })).not.toBeInTheDocument()
  })

  it('keeps the collapsed sidebar closed when Cmd+K opens global search', async () => {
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
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek]')).not.toBeNull()
    })
    fireEvent.keyDown(window, { key: 'k', metaKey: true })

    expect(screen.getByPlaceholderText('Search Vestry')).toBeInTheDocument()
    fireEvent.pointerMove(window, { clientX: 4 })
    expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
      'aria-hidden',
      'true'
    )

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
      'aria-hidden',
      'false'
    )
  })

  it('uses Codex hover intent on the titlebar trigger', async () => {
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
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek]')).not.toBeNull()
    })
    fireEvent.pointerMove(window, { clientX: 100 })

    const trigger = container.querySelector<HTMLButtonElement>('[data-app-shell-sidebar-trigger]')
    if (!trigger) throw new Error('Expected the desktop sidebar trigger')
    fireEvent.pointerEnter(trigger)

    await new Promise((resolve) => window.setTimeout(resolve, 50))
    expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
      'aria-hidden',
      'true'
    )

    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
        'aria-hidden',
        'false'
      )
    })

    fireEvent.pointerLeave(trigger)
    fireEvent.pointerMove(window, { clientX: 600 })
    expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
      'aria-hidden',
      'true'
    )
  })

  it('keeps the floating sidebar header controls interactive', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/overview']}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/overview" element={<div>Overview route</div>} />
              <Route path="/settings/profile" element={<div>Profile route</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'Collapse sidebar' })[0])
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek-layer]')).not.toBeNull()
    })
    fireEvent.pointerMove(window, { clientX: 4 })

    const panel = container.querySelector<HTMLElement>('[data-app-sidebar-peek]')
    const layer = container.querySelector<HTMLElement>('[data-app-sidebar-peek-layer]')
    if (!panel) throw new Error('Expected the floating sidebar panel')
    if (!layer) throw new Error('Expected the floating sidebar layer')
    await waitFor(() => expect(panel).toHaveAttribute('aria-hidden', 'false'))

    fireEvent.click(within(panel).getByRole('button', { name: 'Account menu (Vestry Demo)' }))
    expect(screen.getByRole('link', { name: 'Settings' })).toBeInTheDocument()
    expect(layer).toHaveAttribute('data-app-sidebar-peek-portal-active', 'true')
    expect(layer).toHaveClass('z-[40]')
    fireEvent.keyDown(document, { key: 'Escape' })

    fireEvent.pointerMove(window, { clientX: 4 })
    await waitFor(() => expect(panel).toHaveAttribute('aria-hidden', 'false'))
    fireEvent.click(within(panel).getByRole('button', { name: 'Search Vestry' }))
    expect(screen.getByPlaceholderText('Search Vestry')).toBeInTheDocument()
    expect(layer).toHaveClass('z-[40]')
    fireEvent.keyDown(document, { key: 'Escape' })

    fireEvent.pointerMove(window, { clientX: 4 })
    await waitFor(() => expect(panel).toHaveAttribute('aria-hidden', 'false'))
    fireEvent.click(within(panel).getByRole('button', { name: 'Add transaction' }))
    expect(screen.getByTestId('transaction-editor-dialog')).toBeInTheDocument()
    expect(layer).toHaveClass('z-[40]')
  })

  it('keeps the collapsed titlebar trigger outside the Electron drag region', async () => {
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
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek-layer]')).not.toBeNull()
    })

    const trigger = container.querySelector<HTMLButtonElement>('[data-app-shell-sidebar-trigger]')
    expect(trigger).not.toBeNull()
    expect(trigger).toHaveClass('electron-no-drag', 'pointer-events-auto')
    expect(trigger?.closest('.electron-drag-region')).toBeNull()

    if (!trigger) throw new Error('Expected the desktop sidebar trigger')
    fireEvent.pointerMove(window, { clientX: 100 })
    fireEvent.pointerEnter(trigger)
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek]')).toHaveAttribute(
        'aria-hidden',
        'false'
      )
    })
    fireEvent.click(trigger)
    expect(trigger).toHaveAttribute('aria-label', 'Collapse sidebar')
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
  })

  it('renders the complete sidebar as a non-modal, resizable floating panel', async () => {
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
    await waitFor(() => {
      expect(container.querySelector('[data-app-sidebar-peek-layer]')).not.toBeNull()
    })
    fireEvent.pointerMove(window, { clientX: 100 })
    fireEvent.pointerMove(window, { clientX: 4 })

    const layer = container.querySelector<HTMLElement>('[data-app-sidebar-peek-layer]')
    const panel = container.querySelector<HTMLElement>('[data-app-sidebar-peek]')
    const activationStrip = container.querySelector<HTMLElement>('[data-app-sidebar-peek-trigger]')

    expect(layer).toHaveAttribute('aria-hidden', 'false')
    expect(panel).toContainElement(screen.getByTestId('chat-session-sidebar'))
    expect(screen.queryByRole('button', { name: 'Help' })).not.toBeInTheDocument()
    expect(panel).toContainElement(screen.getByRole('link', { name: 'Accounts' }))
    expect(layer?.querySelector('[role="separator"]')).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Dismiss navigation' })).not.toBeInTheDocument()
    expect(activationStrip).not.toBeNull()
    expect(activationStrip?.style.width).toBe('12px')
    expect(activationStrip).toHaveClass('pointer-events-none')
    expect(screen.getAllByTestId('chat-session-sidebar')).toHaveLength(1)
  })

  it('auto-collapses and restores at the Codex shell-width threshold until manually overridden', () => {
    let resizeCallback: ResizeObserverCallback | null = null
    class ResizeObserverMock implements ResizeObserver {
      constructor(callback: ResizeObserverCallback) {
        resizeCallback = callback
      }
      disconnect() {}
      observe() {}
      unobserve() {}
    }
    vi.stubGlobal('ResizeObserver', ResizeObserverMock)

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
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

    const resize = (width: number) => {
      act(() => {
        resizeCallback?.([{ contentRect: { width } } as ResizeObserverEntry], {} as ResizeObserver)
      })
    }

    resize(700)
    expect(screen.getAllByRole('button', { name: 'Expand sidebar' }).length).toBeGreaterThan(0)
    resize(900)
    expect(screen.getAllByRole('button', { name: 'Collapse sidebar' }).length).toBeGreaterThan(0)

    fireEvent.click(screen.getAllByRole('button', { name: 'Collapse sidebar' })[0])
    resize(700)
    resize(900)
    expect(screen.getAllByRole('button', { name: 'Expand sidebar' }).length).toBeGreaterThan(0)
  })
})
