import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { UserDataCacheBoundary } from './UserDataCacheBoundary'

const authState = vi.hoisted(() => ({
  current: {
    status: 'authed',
    me: { id: 'user-a' },
  },
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => authState.current,
}))

function renderBoundary(queryClient: QueryClient) {
  return render(
    <QueryClientProvider client={queryClient}>
      <UserDataCacheBoundary>
        <div>child</div>
      </UserDataCacheBoundary>
    </QueryClientProvider>
  )
}

describe('UserDataCacheBoundary', () => {
  beforeEach(() => {
    authState.current = {
      status: 'authed',
      me: { id: 'user-a' },
    }
  })

  it('clears cached user data when the authenticated user changes', () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = renderBoundary(queryClient)

    queryClient.setQueryData(['quant', 'deepscan'], { owner: 'user-a' })
    expect(queryClient.getQueryData(['quant', 'deepscan'])).toEqual({ owner: 'user-a' })

    authState.current = {
      status: 'authed',
      me: { id: 'user-b' },
    }
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UserDataCacheBoundary>
          <div>child</div>
        </UserDataCacheBoundary>
      </QueryClientProvider>
    )

    expect(queryClient.getQueryData(['quant', 'deepscan'])).toBeUndefined()
  })

  it('clears cached user data when the session becomes unauthenticated', () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = renderBoundary(queryClient)

    queryClient.setQueryData(['/ledgers'], { owner: 'user-a' })
    expect(queryClient.getQueryData(['/ledgers'])).toEqual({ owner: 'user-a' })

    authState.current = {
      status: 'unauthed',
      me: null,
    }
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <UserDataCacheBoundary>
          <div>child</div>
        </UserDataCacheBoundary>
      </QueryClientProvider>
    )

    expect(queryClient.getQueryData(['/ledgers'])).toBeUndefined()
  })
})
