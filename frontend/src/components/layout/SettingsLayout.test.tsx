import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { waitFor } from '@testing-library/react'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { SettingsLayout } from './SettingsLayout'
import { setIconStyle } from '@/components/icons/iconStylePreference'

vi.mock('@/shared/api', () => ({
  customFetch: async () => ({
    slots: [
      {
        slot: 'title_generation',
        title: 'Session titles',
        provider: 'deepseek',
        has_enable_flag: false,
      },
    ],
  }),
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { isAdmin: false } }),
}))

vi.mock('@/shared/api/runtime', () => ({
  isLocalAppMode: () => false,
}))

describe('SettingsLayout', () => {
  afterEach(() => {
    act(() => setIconStyle('vestry'))
    Reflect.deleteProperty(window, 'vestryDesktop')
  })

  it('exposes archived chats alongside data controls', () => {
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter initialEntries={['/settings/archived-chats']}>
          <Routes>
            <Route path="/settings" element={<SettingsLayout />}>
              <Route path="archived-chats" element={<div>Archived chats page</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )

    expect(screen.getByRole('heading', { name: 'Data & privacy' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Archived chats' })).toHaveAttribute(
      'href',
      '/settings/archived-chats'
    )
    expect(screen.getByRole('link', { name: 'Data controls' })).toHaveAttribute(
      'href',
      '/settings/data-controls'
    )
  })

  it('exposes AI providers to every authenticated user', () => {
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter initialEntries={['/settings/ai-providers']}>
          <Routes>
            <Route path="/settings" element={<SettingsLayout />}>
              <Route path="ai-providers" element={<div>AI provider keys page</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )

    expect(screen.getByRole('link', { name: 'AI providers' })).toHaveAttribute(
      'href',
      '/settings/ai-providers'
    )
  })

  it('keeps primary destinations out of settings navigation', () => {
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter initialEntries={['/settings/general']}>
          <Routes>
            <Route path="/settings" element={<SettingsLayout />}>
              <Route path="general" element={<div>General settings page</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )

    expect(screen.queryByRole('link', { name: 'Budgeting' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Categories' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Memory' })).toHaveAttribute('href', '/settings/memory')
    expect(screen.queryByRole('link', { name: 'CSV imports' })).not.toBeInTheDocument()
  })

  function renderSearch() {
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter initialEntries={['/settings/profile']}>
          <Routes>
            <Route path="/settings" element={<SettingsLayout />}>
              <Route path="profile" element={<div>Profile page</div>} />
              <Route
                path="suggested-prompts"
                element={
                  <div id="settings-frequency" className="settings-target">
                    <button type="button">Suggested prompts page</button>
                  </div>
                }
              />
              <Route path="memory" element={<div>Memory page</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )
    return screen.getByRole('searchbox', { name: 'Search settings' })
  }

  it('renders every sidebar control and search result from Vestry while retaining Classic', () => {
    const search = renderSearch()
    const sidebar = search.closest('aside')
    if (!sidebar) throw new Error('Settings search must be inside the sidebar')
    const icons = () => [...sidebar.querySelectorAll('svg')]
    expect(icons().length).toBeGreaterThan(2)
    for (const icon of icons()) expect(icon).toHaveAttribute('data-vestry-icon')
    expect(screen.getByRole('link', { name: 'Category icons' }).querySelector('svg'))
      .toHaveAttribute('data-vestry-icon', 'color_palette')
    expect(screen.getByRole('link', { name: 'Skills' }).querySelector('svg'))
      .toHaveAttribute('data-vestry-icon', 'ui_skills_procedure')

    act(() => setIconStyle('classic'))
    for (const icon of icons()) expect(icon).toHaveAttribute('data-classic-icon')
    act(() => setIconStyle('vestry'))

    fireEvent.change(search, { target: { value: 'keys' } })
    expect(screen.getByRole('link', { name: 'AI providers' }).querySelector('svg'))
      .toHaveAttribute('data-vestry-icon', 'ui_keys')
    expect(screen.getByRole('button', { name: 'Clear search' }).querySelector('svg'))
      .toHaveAttribute('data-vestry-icon', 'ui_close')
    for (const icon of icons()) expect(icon).toHaveAttribute('data-vestry-icon')
  })

  it('replaces groups with setting results and navigates to the owning page', async () => {
    const search = renderSearch()
    fireEvent.change(search, { target: { value: 'frequency' } })

    const results = within(screen.getByRole('navigation', { name: 'Settings search results' }))
    const frequency = results.getByRole('link', { name: 'Update frequency Suggested prompts' })
    expect(frequency).toHaveAttribute('href', '/settings/suggested-prompts#settings-frequency')
    expect(results.getAllByRole('link')).toHaveLength(1)
    expect(screen.queryByRole('heading', { name: 'Agent' })).not.toBeInTheDocument()
    fireEvent.click(frequency)
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Suggested prompts page' })).toHaveFocus()
    )

    fireEvent.click(screen.getByRole('button', { name: 'Clear search' }))
    expect(search).toHaveValue('')
    expect(search).toHaveFocus()
    expect(screen.getByRole('heading', { name: 'Agent' })).toBeInTheDocument()
    expect(
      screen.queryByRole('navigation', { name: 'Settings search results' })
    ).not.toBeInTheDocument()
  })

  it('searches page names and nested settings regardless of case or extra whitespace', async () => {
    const search = renderSearch()
    fireEvent.change(search, { target: { value: '  MeMoRy  ' } })
    const results = within(screen.getByRole('navigation', { name: 'Settings search results' }))
    expect(results.getByRole('link', { name: 'Memory' })).toHaveAttribute(
      'href',
      '/settings/memory'
    )
    expect(results.getByRole('link', { name: 'Memory Suggested prompts' })).toHaveAttribute(
      'href',
      '/settings/suggested-prompts#settings-source-memory'
    )
    expect(results.getByRole('link', { name: 'Organize memory Memory' })).toBeInTheDocument()
    expect(results.getByRole('link', { name: 'Use memory in answers Memory' })).toBeInTheDocument()

    fireEvent.change(search, { target: { value: 'font weight' } })
    expect(screen.getByRole('link', { name: 'Font weight Appearance' })).toHaveAttribute(
      'href', '/settings/appearance#settings-font-weight'
    )
    fireEvent.change(search, { target: { value: 'time zone' } })
    expect(screen.getByRole('link', { name: 'Timezone General' })).toHaveAttribute(
      'href',
      '/settings/general#settings-timezone'
    )
    fireEvent.change(search, { target: { value: 'session titles' } })
    expect(await screen.findByRole('link', { name: 'Session titles AI models' })).toHaveAttribute(
      'href',
      '/settings/ai-models#settings-model-title_generation'
    )
    fireEvent.change(search, { target: { value: '重置账户' } })
    expect(screen.getByRole('link', { name: 'Reset Vestry data Data controls' })).toHaveAttribute(
      'href',
      '/settings/data-controls#settings-reset-data'
    )
    fireEvent.keyDown(search, { key: 'Escape' })
    expect(search).toHaveValue('')
    expect(screen.queryByRole('button', { name: 'Clear search' })).not.toBeInTheDocument()
  })

  it('shows an empty result state and treats whitespace as an empty search', () => {
    const search = renderSearch()
    fireEvent.change(search, { target: { value: 'not-a-setting' } })
    expect(screen.getByRole('status')).toHaveTextContent('No settings found')
    expect(within(screen.getByRole('navigation')).queryAllByRole('link')).toHaveLength(0)
    fireEvent.change(search, { target: { value: '   ' } })
    expect(screen.getByRole('heading', { name: 'Agent' })).toBeInTheDocument()
  })

  it('only searches desktop destinations and backup actions when they are available', () => {
    const search = renderSearch()
    fireEvent.change(search, { target: { value: 'backup' } })
    expect(screen.getByRole('status')).toHaveTextContent('No settings found')
    fireEvent.change(search, { target: { value: 'menu bar' } })
    expect(screen.getByRole('status')).toHaveTextContent('No settings found')

    Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: {} })
    fireEvent.change(search, { target: { value: 'backup' } })
    expect(screen.getByRole('link', { name: 'Export backup Data controls' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Restore backup Data controls' })).toBeInTheDocument()
    fireEvent.change(search, { target: { value: 'menu bar' } })
    expect(screen.getByRole('link', { name: 'Show in menu bar General' })).toHaveAttribute(
      'href',
      '/settings/general#settings-menu-bar'
    )
  })
})
