import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { SettingsLayout } from './SettingsLayout'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { isAdmin: false } }),
}))

vi.mock('@/shared/api/runtime', () => ({
  isLocalAppMode: () => false,
}))

describe('SettingsLayout', () => {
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
    expect(screen.getByRole('heading', { name: 'Archived' }).parentElement).toHaveClass('h-4')
    expect(screen.getByRole('heading', { name: 'Archived' }).parentElement).not.toHaveClass(
      'h-[13px]'
    )
  })
})
