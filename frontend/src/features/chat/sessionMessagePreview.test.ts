import { QueryClient, QueryObserver, onlineManager } from '@tanstack/react-query'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { customFetch } from '@/shared/api'
import { describe, expect, it, vi } from 'vitest'
import { residentSessionPreview, sessionMessagePreview, sessionPreviewQueryOptions } from './sessionMessagePreview'

vi.mock('@/shared/api', () => ({ customFetch: vi.fn() }))

describe('session navigation previews', () => {
  it('uses the published text projection without requiring full history or evidence', () => {
    expect(sessionMessagePreview([{ id: 'turn', preview_text: 'Cash is 12.50 HKD.' }])).toEqual({ text: 'Cash is 12.50 HKD.' })
    expect(sessionMessagePreview([{ id: 'cards', preview_text: '' }])).toEqual({ text: '' })
    expect(sessionMessagePreview([{ id: 'pending', preview_text: null }])).toBeNull()
    expect(sessionMessagePreview([{ response_summary: 'Unpublished draft' }])).toBeNull()
    expect(sessionMessagePreview([])).toBeNull()
  })

  it('uses the same canonical text locally and does not substitute an earlier reply', () => {
    const answer = attributedAnswerFixture('Cash is 12.50 HKD.')
    const earlier = { id: 1, role: 'strategist' as const, content: 'Draft', timestamp: '', ...answer }
    expect(residentSessionPreview([earlier])).toEqual({ text: answer.document.plain_text })
    expect(residentSessionPreview([earlier, { id: 2, role: 'strategist', content: 'New draft', timestamp: '' }])).toBeNull()
    expect(residentSessionPreview([earlier, { id: 3, role: 'user', content: 'New question', timestamp: '' }])).toBeNull()
    expect(sessionMessagePreview([{ preview_text: 'Earlier answer' }, { preview_text: null }])).toBeNull()
  })

  it('does not reuse a cached full-history result for the new navigation contract', async () => {
    const client = new QueryClient()
    const session = { id: 'session-a', displayAt: 'revision-1' }
    client.setQueryData(['chat-session-message-preview', 'http://localhost', 'actor-a', session.id, session.displayAt], { source: {} })
    vi.mocked(customFetch).mockReset().mockResolvedValue([{ id: 'turn', preview_text: 'Published text' }])
    expect(await client.fetchQuery(sessionPreviewQueryOptions('actor-a', 'http://localhost', session))).toEqual({ text: 'Published text' })
    expect(customFetch).toHaveBeenCalledTimes(1)
    client.clear()
  })

  it('finishes a confirmed request after closing and shares it on return', async () => {
    let resolve!: (rows: Record<string, unknown>[]) => void
    vi.mocked(customFetch).mockReset().mockImplementation(() => new Promise((done) => { resolve = done }))
    const client = new QueryClient()
    const options = sessionPreviewQueryOptions('actor-a', 'http://localhost', { id: 'slow-session' })
    const observer = new QueryObserver(client, options)
    const unsubscribe = observer.subscribe(() => {})
    const signal = vi.mocked(customFetch).mock.calls[0][2] as AbortSignal
    expect(vi.mocked(customFetch).mock.calls[0][0]).toBe('/agents/sessions/slow-session/history?preview=true')
    unsubscribe()
    expect(signal.aborted).toBe(false)
    resolve([{ id: 'turn', preview_text: 'Loaded while closed' }])
    expect(await client.fetchQuery(options)).toEqual({ text: 'Loaded while closed' })
    expect(await client.fetchQuery(options)).toEqual({ text: 'Loaded while closed' })
    expect(customFetch).toHaveBeenCalledTimes(1)
    client.clear()
  })

  it('requests the local backend even when the browser reports offline', async () => {
    const client = new QueryClient()
    const wasOnline = onlineManager.isOnline()
    vi.mocked(customFetch).mockReset().mockResolvedValue([])
    onlineManager.setOnline(false)
    try {
      const request = client.fetchQuery(sessionPreviewQueryOptions('actor-a', 'http://localhost', { id: 'session-a' }))
      expect(customFetch).toHaveBeenCalledTimes(1)
      expect(await request).toBeNull()
    } finally {
      client.clear()
      onlineManager.setOnline(wasOnline)
    }
  })

  it('isolates the existing query cache by actor and message revision', () => {
    const session = { id: 'session-a', displayAt: 'revision-1' }
    const options = sessionPreviewQueryOptions('actor-a', 'http://localhost', session)
    expect(sessionPreviewQueryOptions('actor-b', 'http://localhost', session).queryKey).not.toEqual(options.queryKey)
    expect(sessionPreviewQueryOptions('actor-a', 'http://localhost', { ...session, displayAt: 'revision-2' }).queryKey).not.toEqual(options.queryKey)
  })
})
