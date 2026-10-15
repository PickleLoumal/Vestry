import type { SessionSummary } from '@/shared/api/generated/model'
import { QueryClient, onlineManager } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { sessionListQueryOptions } from './sessionListQuery'

const api = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: api.fetch }))

describe('resident session-list query ownership', () => {
  it.each([false, true])(
    'still attempts the original request while offline (failure: %s)',
    async (fails) => {
      const client = new QueryClient()
      const wasOnline = onlineManager.isOnline()
      onlineManager.setOnline(false)
      const error = new Error('local backend unavailable')
      api.fetch.mockReset()
      if (fails) api.fetch.mockRejectedValue(error)
      else api.fetch.mockResolvedValue([])
      try {
        const request = client.fetchQuery(
          sessionListQueryOptions('actor-a', 'http://localhost:8000')
        )
        expect(api.fetch).toHaveBeenCalledTimes(1)
        if (fails) await expect(request).rejects.toBe(error)
        else expect(await request).toEqual([])
        expect(api.fetch).toHaveBeenCalledTimes(1)
        expect(client.getQueryCache().getAll()[0]?.state.fetchStatus).toBe('idle')
      } finally {
        client.clear()
        onlineManager.setOnline(wasOnline)
      }
    }
  )

  it('shares an in-flight request only within the same actor and API host', async () => {
    const client = new QueryClient()
    let resolve!: (rows: SessionSummary[]) => void
    api.fetch
      .mockReset()
      .mockImplementationOnce(
        () =>
          new Promise<SessionSummary[]>((done) => {
            resolve = done
          })
      )
      .mockResolvedValue([])
    const options = sessionListQueryOptions('actor-a', 'http://localhost:8000')
    const first = client.fetchQuery(options)
    const second = client.fetchQuery(options)
    expect(api.fetch).toHaveBeenCalledTimes(1)
    resolve([])
    expect(await first).toEqual([])
    expect(await second).toEqual([])
    await client.fetchQuery(sessionListQueryOptions('actor-b', 'http://localhost:8000'))
    await client.fetchQuery(sessionListQueryOptions('actor-a', 'http://localhost:9000'))
    expect(api.fetch).toHaveBeenCalledTimes(3)
    expect(client.getQueryCache().getAll()).toHaveLength(3)
    client.clear()
  })

  it('the existing auth-boundary cancel-and-clear contract prevents a late request from repopulating rows', async () => {
    const client = new QueryClient()
    let resolve!: (rows: SessionSummary[]) => void
    api.fetch.mockReset().mockImplementationOnce(
      () =>
        new Promise<SessionSummary[]>((done) => {
          resolve = done
        })
    )
    const options = sessionListQueryOptions('actor-a', 'http://localhost:8000')
    const request = client.fetchQuery(options).catch(() => undefined)
    const signal = api.fetch.mock.calls[0][2] as AbortSignal
    await client.cancelQueries()
    client.clear()
    expect(signal.aborted).toBe(true)
    resolve([{ session_id: 'private-a', title: 'Private A' } as SessionSummary])
    await request
    expect(client.getQueryData(options.queryKey)).toBeUndefined()
    expect(client.getQueryCache().getAll()).toHaveLength(0)
  })
})
