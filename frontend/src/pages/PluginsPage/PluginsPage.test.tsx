import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { PluginDetailPage, PluginsPage } from './index'

vi.mock('./GmailPluginActions', () => ({ GmailPluginActions: () => null }))
vi.mock('./MessagesPluginActions', () => ({ MessagesPluginActions: () => null }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ status: 'authed', me: { id: 'owner' } }) }))

function ChatDestination() {
  const location = useLocation()
  return <output data-testid="destination">{location.search}</output>
}

describe('document plugins', () => {
  it.each([
    ['spreadsheets', 'Spreadsheets'], ['pdf', 'PDF'],
  ])('opens %s from search and starts a chat with its mention', (id, name) => {
    const { container } = render(
      <MemoryRouter initialEntries={['/plugins']}>
        <Routes>
          <Route path="/plugins" element={<PluginsPage />} />
          <Route path="/plugins/:pluginId" element={<PluginDetailPage />} />
          <Route path="/chat" element={<ChatDestination />} />
        </Routes>
      </MemoryRouter>
    )
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: name } })
    const card = container.querySelector(`[data-plugin-card="${id}"]`)
    expect(card).not.toBeNull()
    expect(container.querySelectorAll('[data-plugin-card]')).toHaveLength(1)
    if (!card) throw new Error(`Missing plugin card: ${id}`)
    fireEvent.click(card)
    expect(screen.getByRole('heading', { name })).toBeInTheDocument()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try now' }))
    const query = new URLSearchParams(screen.getByTestId('destination').textContent ?? '')
    expect(query.get('plugin')).toBe(id)
    expect(query.get('prefill')).toMatch(new RegExp(`^@${name} `))
    expect(query.get('new')).toBe('1')
  })
})
