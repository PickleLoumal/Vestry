import { useUserAuth } from '@/contexts/UserAuthContext'
import { Navigate, Outlet, useLocation } from 'react-router-dom'

export function RequireUser() {
  const { status } = useUserAuth()
  const location = useLocation()

  if (status === 'loading') {
    return <div className="p-6 text-sm text-zinc-500">Loading session…</div>
  }
  if (status !== 'authed') {
    return <Navigate to="/login" replace state={{ from: location }} />
  }
  return <Outlet />
}
