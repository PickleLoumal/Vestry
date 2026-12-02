import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { RequireUser } from './RequireUser'

const authState = vi.hoisted(() => ({ status: 'loading' }))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => authState,
}))

function renderGate() {
  return render(
    <MemoryRouter initialEntries={['/overview']}>
      <Routes>
        <Route element={<RequireUser />}>
          <Route path="/overview" element={<div>Protected overview</div>} />
        </Route>
        <Route path="/login" element={<div>Login page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('RequireUser', () => {
  it('shows the empty application shell while the user session is restored', () => {
    authState.status = 'loading'

    const { container } = renderGate()

    expect(
      screen.getByRole('status', { name: 'Restoring your Vestry workspace' })
    ).toBeInTheDocument()
    expect(screen.getByTestId('user-auth-loading-sidebar')).toBeInTheDocument()
    expect(screen.getByTestId('user-auth-loading-content')).toBeInTheDocument()
    expect(container.querySelector('.animate-pulse')).toBeNull()
    expect(screen.queryByText('Loading session…')).not.toBeInTheDocument()
    expect(screen.queryByText('Protected overview')).not.toBeInTheDocument()
  })

  it('renders the protected route after authentication succeeds', () => {
    authState.status = 'authed'

    renderGate()

    expect(screen.getByText('Protected overview')).toBeInTheDocument()
    expect(screen.queryByTestId('user-auth-loading')).not.toBeInTheDocument()
  })

  it('redirects to login when the user is not authenticated', () => {
    authState.status = 'unauthed'

    renderGate()

    expect(screen.getByText('Login page')).toBeInTheDocument()
  })
})
