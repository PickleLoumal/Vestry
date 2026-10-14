import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useAccountUsage } from './useAccountUsage'

const api = vi.hoisted(() => vi.fn())
const auth = vi.hoisted(() => ({
  me: { authenticated: true, id: 'owner', timezone: 'Asia/Hong_Kong' },
}))
const calendar = vi.hoisted(() => ({ today: '2026-10-13' }))
vi.mock('@/shared/api', () => ({ customFetch: api }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => auth }))
vi.mock('@/hooks/useLocalDateKey', () => ({ useLocalDateKey: () => calendar.today }))

function Menu() {
  const usage = useAccountUsage()
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(!open)}>
        Toggle menu
      </button>
      {open && <span>{usage.data?.total_tokens ?? '—'}</span>}
    </>
  )
}

function show(client: QueryClient) {
  return render(
    <QueryClientProvider client={client}>
      <Menu />
    </QueryClientProvider>
  )
}

const response = (tokens: number) => ({
  start_date: '2026-10-01',
  end_date: '2026-10-13',
  timezone: 'Asia/Hong_Kong',
  total_tokens: tokens,
})
const key = ['ai-usage', 'tokens', 'owner', '2026-10-01', '2026-10-13', 'Asia/Hong_Kong']
const clients: QueryClient[] = []
function client() {
  const value = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(value)
  return value
}

describe('resident account usage', () => {
  beforeEach(() => {
    api.mockReset()
    auth.me = { authenticated: true, id: 'owner', timezone: 'Asia/Hong_Kong' }
    calendar.today = '2026-10-13'
  })
  afterEach(() => {
    for (const value of clients.splice(0)) value.clear()
    vi.useRealTimers()
  })

  it('loads before opening and reuses data through repeated open/close and remount', async () => {
    api.mockResolvedValue(response(123))
    const cache = client()
    const view = show(cache)
    await waitFor(() => expect(cache.getQueryData(key)).toEqual(response(123)))
    expect(api).toHaveBeenCalledWith(
      '/ai/usage/tokens?start_date=2026-10-01&end_date=2026-10-13',
      {},
      expect.any(AbortSignal)
    )
    for (let i = 0; i < 3; i++) {
      fireEvent.click(screen.getByRole('button'))
      expect(screen.getByText('123')).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button'))
    }
    view.unmount()
    show(cache)
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByText('123')).toBeInTheDocument()
    expect(api).toHaveBeenCalledTimes(1)
  })

  it('refreshes with the menu closed and retains the visible value during refresh and errors', async () => {
    vi.useFakeTimers()
    const cache = client()
    cache.setQueryData(key, response(123))
    let finish: (value: ReturnType<typeof response>) => void = () => {}
    api.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        })
    )
    show(cache)
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(api).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByText('123')).toBeInTheDocument()
    await act(async () => {
      finish(response(150))
      await vi.advanceTimersByTimeAsync(1)
    })
    expect(screen.getByText('150')).toBeInTheDocument()
    api.mockRejectedValueOnce(new Error('offline'))
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(screen.getByText('150')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button'))
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByText('150')).toBeInTheDocument()
    expect(api).toHaveBeenCalledTimes(2)
  })

  it('does not carry usage across actors or months and distinguishes unavailable data from zero', async () => {
    const cache = client()
    cache.setQueryData(key, response(123))
    api.mockImplementation(() => new Promise(() => {}))
    const view = show(cache)
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByText('123')).toBeInTheDocument()
    auth.me = { ...auth.me, id: 'other' }
    view.rerender(
      <QueryClientProvider client={cache}>
        <Menu />
      </QueryClientProvider>
    )
    expect(screen.queryByText('123')).not.toBeInTheDocument()
    expect(screen.getByText('—')).toBeInTheDocument()
    expect(api).toHaveBeenCalledTimes(1)
    calendar.today = '2026-11-01'
    view.rerender(
      <QueryClientProvider client={cache}>
        <Menu />
      </QueryClientProvider>
    )
    expect(api).toHaveBeenLastCalledWith(
      '/ai/usage/tokens?start_date=2026-11-01&end_date=2026-11-01',
      {},
      expect.any(AbortSignal)
    )
    act(() =>
      cache.setQueryData(
        ['ai-usage', 'tokens', 'other', '2026-11-01', '2026-11-01', 'Asia/Hong_Kong'],
        response(0)
      )
    )
    await waitFor(() => expect(screen.getByText('0')).toBeInTheDocument())
  })
})
