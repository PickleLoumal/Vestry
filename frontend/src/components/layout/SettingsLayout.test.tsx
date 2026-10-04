import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { SettingsLayout } from './SettingsLayout'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { isAdmin: false } }),
}))

vi.mock('@/shared/api/runtime', () => ({
  isLocalAppMode: () => false,
}))

describe('SettingsLayout', () => {
  afterEach(() => {
    Reflect.deleteProperty(window, 'vestryDesktop')
  })

  it('exposes archived chats in an independent Archived section', () => {
    render(
      <MemoryRouter initialEntries={['/settings/archived-chats']}>
        <Routes>
          <Route path="/settings" element={<SettingsLayout />}>
            <Route path="archived-chats" element={<div>Archived chats page</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByRole('heading', { name: 'Archived' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Archived chats' })).toHaveAttribute(
      'href',
      '/settings/archived-chats'
    )
    expect(screen.getByRole('link', { name: 'Privacy and diagnostics' })).toHaveAttribute(
      'href',
      '/settings/privacy'
    )
    expect(screen.getByRole('heading', { name: 'Archived' }).parentElement).toHaveClass('h-4')
    expect(screen.getByRole('heading', { name: 'Archived' }).parentElement).not.toHaveClass(
      'h-[13px]'
    )
    expect(screen.getByText('Archived chats page').closest('[data-settings-layout]')).toHaveClass(
      'select-none',
      '[&_input]:select-text',
      '[&_textarea]:select-text',
      '[&_[contenteditable=true]]:select-text'
    )
  })

  it('exposes AI providers to every authenticated user', () => {
    render(
      <MemoryRouter initialEntries={['/settings/ai-providers']}>
        <Routes>
          <Route path="/settings" element={<SettingsLayout />}>
            <Route path="ai-providers" element={<div>AI provider keys page</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByRole('link', { name: 'API Keys' })).toHaveAttribute(
      'href',
      '/settings/ai-providers'
    )
  })

  it('keeps primary destinations out of settings navigation', () => {
    render(
      <MemoryRouter initialEntries={['/settings/imports/csv']}>
        <Routes>
          <Route path="/settings" element={<SettingsLayout />}>
            <Route path="imports/csv" element={<div>CSV imports page</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.queryByRole('link', { name: 'Budgeting' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Categories' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Memory' })).toHaveAttribute('href', '/settings/memory')
    expect(screen.getByRole('link', { name: 'CSV imports' })).toHaveAttribute(
      'href',
      '/settings/imports/csv'
    )
  })
})
