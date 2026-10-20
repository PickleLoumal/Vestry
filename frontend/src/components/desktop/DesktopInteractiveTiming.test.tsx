import { QueryClient, QueryClientProvider, QueryObserver, useQuery } from '@tanstack/react-query'
import { act, render, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { DesktopInteractiveTiming } from './DesktopInteractiveTiming'
import { reportStartupPhase } from './startupTiming'

vi.mock('./startupTiming', () => ({ reportStartupPhase: vi.fn() }))

it('waits for enabled first-view data without waiting for a disabled prefetch observer', async () => {
  Object.defineProperty(window, 'vestryDesktop', {
    configurable: true, value: { reportStartupPhase: vi.fn().mockResolvedValue(undefined) },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  let finishActive!: () => void
  let finishBackground!: () => void
  const active = new Promise<void>(resolve => { finishActive = resolve })
  const background = new Promise<void>(resolve => { finishBackground = resolve })
  const observer = new QueryObserver(client, { queryKey: ['prefetch'], enabled: false })
  const unsubscribe = observer.subscribe(() => {})
  void client.prefetchQuery({ queryKey: ['prefetch'], queryFn: async () => { await background; return {} } })
  function Route() {
    useQuery({ queryKey: ['visible'], queryFn: async () => { await active; return {} } })
    return <DesktopInteractiveTiming />
  }
  const view = render(<QueryClientProvider client={client}><Route /></QueryClientProvider>)
  try {
    expect(reportStartupPhase).not.toHaveBeenCalledWith('first_screen_interactive')
    await act(async () => { finishActive() })
    await waitFor(() => expect(reportStartupPhase).toHaveBeenCalledWith('first_screen_interactive'))
    expect(client.getQueryState(['prefetch'])?.fetchStatus).toBe('fetching')
  } finally {
    finishBackground()
    unsubscribe()
    view.unmount()
    client.clear()
    delete window.vestryDesktop
  }
})
