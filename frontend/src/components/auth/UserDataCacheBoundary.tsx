import { useUserAuth } from '@/contexts/UserAuthContext'
import { useQueryClient } from '@tanstack/react-query'
import { Fragment, type ReactNode, useLayoutEffect, useRef } from 'react'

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

  // The key is the hard ownership boundary for all non-React-Query state
  // below it (resident chat transcripts, sockets, proposal handlers, drafts).
  // A user change must create a new subtree rather than asking every feature
  // to remember its own cleanup effect.
  return <Fragment key={scope}>{children}</Fragment>
}
