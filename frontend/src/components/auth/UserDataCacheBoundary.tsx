import { useUserAuth } from '@/contexts/UserAuthContext'
import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useLayoutEffect, useRef } from 'react'

function authCacheScope(status: string, userId: string | null | undefined) {
  return status === 'authed' && userId ? `user:${userId}` : `auth:${status}`
}

export function UserDataCacheBoundary({ children }: { children: ReactNode }) {
  const { status, me } = useUserAuth()
  const queryClient = useQueryClient()
  const scope = authCacheScope(status, me?.id)
  const previousScopeRef = useRef<string | null>(null)

  useLayoutEffect(() => {
    const previousScope = previousScopeRef.current
    previousScopeRef.current = scope
    if (previousScope === null || previousScope === scope) return

    void queryClient.cancelQueries()
    queryClient.clear()
  }, [queryClient, scope])

  return <>{children}</>
}
