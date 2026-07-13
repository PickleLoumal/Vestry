import { useUserAuth } from '@/contexts/UserAuthContext'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { UserAuthLoadingShell } from './UserAuthLoadingShell'

export function RequireUser() {
  const { status } = useUserAuth()
  const location = useLocation()

  if (status === 'loading') {
    return <UserAuthLoadingShell />
  }
  if (status !== 'authed') {
    return <Navigate to="/login" replace state={{ from: location }} />
  }
  return <Outlet />
}
