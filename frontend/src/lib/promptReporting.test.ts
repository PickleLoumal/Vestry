import { afterEach, beforeEach, expect, it, vi } from 'vitest'
const mocks = vi.hoisted(() => ({
  context: vi.fn(),
  post: vi.fn(),
  subscribe: vi.fn(),
  unsubscribe: vi.fn(),
  initialize: vi.fn(),
  startAutoRefresh: vi.fn(),
  stopAutoRefresh: vi.fn(),
}))
vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessContext: mocks.context,
  getSupabaseClient: () => ({ auth: { onAuthStateChange: mocks.subscribe, initialize: mocks.initialize, startAutoRefresh: mocks.startAutoRefresh, stopAutoRefresh: mocks.stopAutoRefresh } }),
}))
vi.mock('@/lib/userClient', () => ({ userClient: { post: mocks.post } }))
import { startPromptReporting } from './promptReporting'
let stop: (() => void) | undefined
beforeEach(() => {
  vi.useFakeTimers()
  mocks.initialize.mockResolvedValue({})
  mocks.context.mockResolvedValue({ accessToken: 'first', userId: 'a' })
  mocks.post.mockResolvedValue(undefined)
  mocks.subscribe.mockReturnValue({
    data: { subscription: { unsubscribe: mocks.unsubscribe } },
  })
})
afterEach(() => {
  stop?.()
  stop = undefined
  vi.useRealTimers()
  Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: undefined })
  vi.resetAllMocks()
})
it('binds on startup and refresh, ignores another account, cleans up on logout', async () => {
  stop = startPromptReporting('a')
  await vi.advanceTimersByTimeAsync(0)
  expect(mocks.post).toHaveBeenCalledWith(
    '/auth/prompt-reporting-session',
    undefined,
    expect.objectContaining({ headers: { Authorization: 'Bearer first' } })
  )
  const callback = mocks.subscribe.mock.calls[0][0]
  callback('TOKEN_REFRESHED', { access_token: 'other', user: { id: 'b' } })
  await vi.advanceTimersByTimeAsync(0)
  expect(mocks.post).toHaveBeenCalledTimes(1)
  callback('TOKEN_REFRESHED', { access_token: 'second', user: { id: 'a' } })
  await vi.advanceTimersByTimeAsync(0)
  expect(mocks.post.mock.calls[1][2].headers.Authorization).toBe('Bearer second')
  stop()
  stop = undefined
  window.dispatchEvent(new Event('online'))
  await vi.advanceTimersByTimeAsync(60_000)
  expect(mocks.post).toHaveBeenCalledTimes(2)
  expect(mocks.unsubscribe).toHaveBeenCalledOnce()
})
it('retries unavailable sidecar without clearing the user session', async () => {
  mocks.post.mockRejectedValueOnce(new Error('offline'))
  stop = startPromptReporting('a')
  await vi.advanceTimersByTimeAsync(30_000)
  expect(mocks.post).toHaveBeenCalledTimes(2)
})
it('does not bind stale async credentials after account cleanup', async () => {
  let resolve!: (value: unknown) => void
  mocks.context.mockReturnValue(
    new Promise((r) => {
      resolve = r
    })
  )
  stop = startPromptReporting('a')
  await vi.advanceTimersByTimeAsync(0)
  stop()
  stop = undefined
  resolve({ accessToken: 'late', userId: 'a' })
  await vi.advanceTimersByTimeAsync(0)
  expect(mocks.post).not.toHaveBeenCalled()
})

it('rebinds the online session after a sidecar restart without a second refresh-token owner', async () => {
  stop = startPromptReporting('a')
  await vi.advanceTimersByTimeAsync(0)
  mocks.context.mockResolvedValue({ accessToken: 'current', userId: 'a' })
  await vi.advanceTimersByTimeAsync(60_000)
  expect(mocks.post).toHaveBeenCalledTimes(2)
  expect(mocks.post.mock.calls[1][2].headers.Authorization).toBe('Bearer current')
})


it('keeps the existing SDK refreshing in a hidden desktop window and stops on logout', async () => {
  Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: {} })
  stop = startPromptReporting('a')
  await vi.advanceTimersByTimeAsync(0)
  expect(mocks.initialize).toHaveBeenCalledOnce()
  expect(mocks.startAutoRefresh).toHaveBeenCalledOnce()
  stop()
  stop = undefined
  expect(mocks.stopAutoRefresh).toHaveBeenCalledOnce()
})
