import { onUserUnauthorized } from '@/lib/userClient'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  subscribeDreamRunEvents,
  useActiveDreamRun,
  useCuratedList,
  useDreamRunCancel,
  useDreamRunCreate,
  useDreamRuns,
} from '../useCuratedMemory'

const getSupabaseAccessTokenMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: getSupabaseAccessTokenMock,
}))

const ORIGINAL_FETCH = globalThis.fetch
const encoder = new TextEncoder()

function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  })
}

function wrapper({ children }: PropsWithChildren) {
  return <QueryClientProvider client={makeQueryClient()}>{children}</QueryClientProvider>
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'content-type': 'application/json' },
  })
}

function dreamRun(overrides: Record<string, unknown> = {}) {
  return {
    id: 'run-1',
    user_id: 'alice',
    trigger: 'manual',
    force: false,
    retry_of_run_id: null,
    status: 'running',
    current_phase: 'gate',
    gate_status: null,
    gate_detail: null,
    sessions_since_last: 0,
    inventory_size: 0,
    profile_candidate_count: 0,
    ops_proposed: 0,
    ops_applied: 0,
    deleted_ids: [],
    superseded_ids: [],
    rewritten_ids: [],
    validated_ops: [],
    usage: {},
    error: null,
    cancel_requested_at: null,
    cancel_reason: null,
    started_at: '2026-05-03T00:00:00Z',
    completed_at: null,
    created_at: '2026-05-03T00:00:00Z',
    updated_at: '2026-05-03T00:00:00Z',
    ...overrides,
  }
}

function streamResponse(frames: string[], splitAt?: number): Response {
  const body = frames.join('\n')
  const bytes = encoder.encode(body)
  const chunks = splitAt === undefined ? [bytes] : [bytes.slice(0, splitAt), bytes.slice(splitAt)]
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(chunk)
        controller.close()
      },
    }),
    {
      status: 200,
      headers: { 'content-type': 'text/event-stream' },
    }
  )
}

describe('useCuratedMemory Dream hooks', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
    vi.unstubAllEnvs()
    getSupabaseAccessTokenMock.mockReset()
    vi.useRealTimers()
  })

  it('builds current-user Dream run list URLs without user_id', async () => {
    const calls: string[] = []
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push(url)
      return jsonResponse({ user_id: 'alice', count: 1, runs: [dreamRun()] })
    }) as typeof globalThis.fetch

    const { result } = renderHook(() => useDreamRuns({ limit: 3, status: 'completed' }), {
      wrapper,
    })

    await waitFor(() => expect(result.current.data?.runs).toHaveLength(1))
    expect(calls[0]).toBe('/memory/dream/runs?limit=3&status=completed')
  })

  it('uses current-user Dream create and cancel endpoints without admin headers or user_id', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push({ url, init })
      return jsonResponse({ run: dreamRun({ id: url.includes('cancel') ? 'run-2' : 'run-1' }) })
    }) as typeof globalThis.fetch

    const create = renderHook(() => useDreamRunCreate(), { wrapper })
    const cancel = renderHook(() => useDreamRunCancel(), { wrapper })

    await create.result.current.mutateAsync({
      force: true,
      retry_of_run_id: 'run-0',
    })
    await cancel.result.current.mutateAsync({ runId: 'run-1', reason: 'operator stop' })

    expect(calls[0]).toMatchObject({
      url: '/memory/dream/runs?force=true&retry_of_run_id=run-0',
    })
    expect(calls[0].init?.method).toBe('POST')
    expect(calls[0].init?.credentials).toBe('omit')
    expect((calls[0].init?.headers as Headers).get('X-Vestry-Admin')).toBeNull()
    expect(calls[1].url).toBe('/memory/dream/runs/run-1/cancel?reason=operator+stop')
    expect(calls[1].init?.method).toBe('POST')
    expect(calls[1].init?.credentials).toBe('omit')
    expect((calls[1].init?.headers as Headers).get('X-Vestry-Admin')).toBeNull()
  })

  it('polls active Dream runs on a reusable active-run query key', async () => {
    const client = makeQueryClient()
    globalThis.fetch = (async () =>
      jsonResponse({ user_id: 'alice', count: 1, runs: [dreamRun()] })) as typeof globalThis.fetch

    const { result } = renderHook(() => useActiveDreamRun('alice'), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    })

    await waitFor(() => expect(result.current.data?.id).toBe('run-1'))
    const query = client
      .getQueryCache()
      .find({ queryKey: ['memory', 'dream', 'runs', 1, 'active'] })
    expect((query?.options as { refetchInterval?: unknown } | undefined)?.refetchInterval).toBe(
      10_000
    )
  })

  it('does not fetch active Dream runs until a user is selected', async () => {
    const fetchSpy = vi.fn()
    globalThis.fetch = fetchSpy as unknown as typeof globalThis.fetch

    const { result } = renderHook(() => useActiveDreamRun(null), { wrapper })

    expect(result.current.fetchStatus).toBe('idle')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('does not send user_id when listing current-user memories', async () => {
    const calls: string[] = []
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push(url)
      return jsonResponse({ user_id: 'alice', count: 0, memories: [] })
    }) as typeof globalThis.fetch

    const { result } = renderHook(() => useCuratedList({ memory_type: 'preference' }), { wrapper })

    await waitFor(() => expect(result.current.data?.memories).toHaveLength(0))
    expect(calls).toEqual(['/memory/curated?memory_type=preference'])
  })
})

describe('subscribeDreamRunEvents', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
    vi.unstubAllGlobals()
    getSupabaseAccessTokenMock.mockReset()
    vi.unstubAllEnvs()
  })

  it('parses chunked dream_run_event frames and replays from after_seq', async () => {
    const events: Array<{ seq: number; event: string }> = []
    vi.stubGlobal('localStorage', {
      getItem: vi.fn((key: string) => (key === 'vestry_api_url' ? 'https://railway.test/' : null)),
      setItem: vi.fn(),
      removeItem: vi.fn(),
      clear: vi.fn(),
    })
    getSupabaseAccessTokenMock.mockResolvedValue('supabase-access-token')
    const frame =
      'event: dream_run_event\n' +
      'data: {"run_id":"run-1","seq":2,"event":"gate_checked","phase":"gate","message":"Gate checked","payload":{},"created_at":"2026-05-03T00:00:00Z"}\n\n'
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(typeof input === 'string' ? input : input.toString()).toBe(
        'https://railway.test/memory/dream/runs/run-1/events?after_seq=1'
      )
      expect(init?.credentials).toBe('omit')
      const headers = new Headers(init?.headers)
      expect(headers.get('Authorization')).toBe('Bearer supabase-access-token')
      return streamResponse([frame], 20)
    }) as typeof globalThis.fetch

    const subscription = subscribeDreamRunEvents(
      'run-1',
      { onEvent: (event) => events.push({ seq: event.seq, event: event.event }) },
      { afterSeq: 1 }
    )
    await subscription.done

    expect(events).toEqual([{ seq: 2, event: 'gate_checked' }])
  })

  it('uses the current-user memory SSE URL', async () => {
    const calls: string[] = []
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      calls.push(typeof input === 'string' ? input : input.toString())
      return streamResponse([
        'event: dream_run_event',
        'data: {"run_id":"run-1","seq":1,"event":"gate_checked","phase":"gate","message":"Gate checked","payload":{},"created_at":"2026-05-03T00:00:00Z"}',
        '',
      ])
    }) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', {}).done

    expect(calls[0]).toBe('/memory/dream/runs/run-1/events')
  })

  it('dispatches user unauthorized when SSE setup receives a 401', async () => {
    const unauthorized = vi.fn()
    const unsubscribe = onUserUnauthorized(unauthorized)
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: 'expired' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      })) as typeof globalThis.fetch

    await expect(subscribeDreamRunEvents('run-1', {}).done).rejects.toThrow(
      'Dream run event stream failed with 401'
    )
    unsubscribe()

    expect(unauthorized).toHaveBeenCalledWith({
      url: '/memory/dream/runs/run-1/events',
    })
  })

  it('cancels SSE setup from an external signal without AbortSignal.any', async () => {
    const originalAny = AbortSignal.any
    Object.defineProperty(AbortSignal, 'any', {
      configurable: true,
      value: undefined,
    })
    const external = new AbortController()
    let fetchSignal: AbortSignal | undefined
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      fetchSignal = init?.signal ?? undefined
      return new Promise<Response>((_resolve, reject) => {
        fetchSignal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'))
        })
      })
    }) as typeof globalThis.fetch

    const subscription = subscribeDreamRunEvents('run-1', {}, { signal: external.signal })
    external.abort()

    await expect(subscription.done).rejects.toThrow('Aborted')
    expect(fetchSignal).toBeUndefined()
    Object.defineProperty(AbortSignal, 'any', {
      configurable: true,
      value: originalAny,
    })
  })

  it('reports terminal Dream events', async () => {
    const terminal = vi.fn()
    globalThis.fetch = (async () =>
      streamResponse([
        'event: dream_run_event',
        'data: {"run_id":"run-1","seq":3,"event":"run_completed","phase":"apply","message":"Done","payload":{},"created_at":"2026-05-03T00:00:00Z"}',
        '',
      ])) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', { onTerminal: terminal }).done

    expect(terminal).toHaveBeenCalledWith(
      expect.objectContaining({ event: 'run_completed', seq: 3 })
    )
  })

  it('reports error frames and invalid dream event JSON without stopping later frames', async () => {
    const errorFrame = vi.fn()
    const parseError = vi.fn()
    const events: string[] = []
    globalThis.fetch = (async () =>
      streamResponse([
        'event: error',
        'data: {"message":"stream failed"}',
        '',
        'event: dream_run_event',
        'data: {"run_id":"run-1","seq":',
        '',
        'event: dream_run_event',
        'data: {"run_id":"run-1","seq":4,"event":"run_cancelled","phase":null,"message":"Cancelled","payload":{},"created_at":"2026-05-03T00:00:00Z"}',
        '',
      ])) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', {
      onErrorFrame: errorFrame,
      onParseError: parseError,
      onEvent: (event) => events.push(event.event),
    }).done

    expect(errorFrame).toHaveBeenCalledWith({ message: 'stream failed' })
    expect(parseError).toHaveBeenCalledOnce()
    expect(events).toEqual(['run_cancelled'])
  })

  it('parses multiline data and an EOF final frame without a trailing delimiter', async () => {
    const events: Array<{ seq: number; message: string }> = []
    globalThis.fetch = (async () =>
      streamResponse([
        'event: dream_run_event',
        'data: {"run_id":"run-1","seq":5,',
        'data: "event":"inventory_loaded","phase":"inventory","message":"Inventory loaded","payload":{},"created_at":"2026-05-03T00:00:00Z"}',
      ])) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', {
      onEvent: (event) => events.push({ seq: event.seq, message: event.message }),
    }).done

    expect(events).toEqual([{ seq: 5, message: 'Inventory loaded' }])
  })

  it('uses local session cookies for Dream event streams in local-app mode', async () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    getSupabaseAccessTokenMock.mockResolvedValue('supabase-access-token')
    const calls: Array<{ url: string; init: RequestInit }> = []
    globalThis.fetch = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push({ url, init })
      return streamResponse([
        'event: dream_run_event',
        'data: {"run_id":"run-1","seq":6,"event":"run_completed","phase":null,"message":"Done","payload":{},"created_at":"2026-05-03T00:00:00Z"}',
        '',
      ])
    }) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', { onEvent: vi.fn() }).done

    expect(calls[0]?.url).toBe('/memory/dream/runs/run-1/events')
    const headers = new Headers(calls[0]?.init.headers)
    expect(headers.get('Authorization')).toBeNull()
    expect(calls[0]?.init.credentials).toBe('include')
    expect(getSupabaseAccessTokenMock).not.toHaveBeenCalled()
  })

  it('ignores non-Dream SSE event names', async () => {
    const onEvent = vi.fn()
    globalThis.fetch = (async () =>
      streamResponse([
        'event: runtime_stream_event',
        'data: {"run_id":"run-1","seq":6,"event":"run_completed","phase":null,"message":"Done","payload":{},"created_at":"2026-05-03T00:00:00Z"}',
        '',
      ])) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', { onEvent }).done

    expect(onEvent).not.toHaveBeenCalled()
  })

  it('ignores non-Dream plain-text SSE data without reporting parse errors', async () => {
    const onEvent = vi.fn()
    const onParseError = vi.fn()
    globalThis.fetch = (async () =>
      streamResponse([
        'event: runtime_stream_event',
        'data: plain text heartbeat',
        '',
      ])) as typeof globalThis.fetch

    await subscribeDreamRunEvents('run-1', { onEvent, onParseError }).done

    expect(onEvent).not.toHaveBeenCalled()
    expect(onParseError).not.toHaveBeenCalled()
  })
})
