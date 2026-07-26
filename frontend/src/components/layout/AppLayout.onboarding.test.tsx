import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { id: 'user-1', isAdmin: false, timezone: 'Asia/Hong_Kong' },
  }),
}))

vi.mock('@/contexts/AdminAuthContext', () => ({
  useAdminAuth: () => ({ status: 'unauthed', me: null }),
}))

vi.mock('@/features/automations/hooks', () => ({
  useUnreadAutomationRunCount: () => ({ data: 0, dataUpdatedAt: 0 }),
}))

vi.mock('@/hooks/useLocalDateKey', () => ({
  useLocalDateKey: () => '2026-07-11',
  formatLongLocalDateKey: () => 'July 11, 2026',
}))

vi.mock('@/pages/ChatPage/useEnvironmentContext', () => ({
  useEnvironmentContext: () => ({ city: null, temperature: null, weatherCode: null }),
}))

vi.mock('@/shared/api/runtime', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/runtime')>()),
  isLocalAppMode: () => true,
}))

describe('AppLayout onboarding focus mode', () => {
  it('renders the onboarding outlet without normal navigation chrome', () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/onboarding']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/onboarding" element={<div>Focused onboarding</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByText('Focused onboarding')).toBeInTheDocument()
    expect(container.querySelector('[data-onboarding-focus-layout]')).toBeInTheDocument()
    expect(container.querySelector('.electron-titlebar-h')).not.toBeInTheDocument()
    expect(container.querySelector('[data-app-sidebar]')).not.toBeInTheDocument()
    expect(screen.queryByText('Core Ledger')).not.toBeInTheDocument()
  })
})
