import { readFileSync } from 'node:fs'
import { afterEach, expect, it } from 'vitest'
import { render, screen, fireEvent, cleanup, waitFor, within } from '@testing-library/react'
import { safeParseRuntimeStreamEvent } from '@/shared/api/streaming'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'

const replayPath = process.env.VESTRY_MEMORY_REPLAY
afterEach(cleanup)

it.skipIf(!replayPath)(
  'accepts the actual desktop answer and displays its evidence confidence',
  async () => {
    const replay = JSON.parse(readFileSync(replayPath!, 'utf8'))
    const event = replay.find((frame: any) => frame.method === 'vestry/answer/document')
    const parsed = safeParseRuntimeStreamEvent({
      ...event.params,
      event: 'answer_document',
    })
    expect(parsed.success ? [] : parsed.error.issues).toEqual([])
    if (!parsed.success || parsed.data.event !== 'answer_document') return
    expect(parsed.data.final_response_identity.memory_citation?.entries.length).toBeGreaterThan(0)
    render(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: parsed.data.final_response_identity.item_id,
          revealOrigin: 'immediate',
          document: parsed.data.document,
          attribution: parsed.data.attribution,
        }}
      />
    )
    const derived = parsed.data.attribution.evidence.find(
      (entry: any) =>
        entry.kind === 'calculation' &&
        screen.queryAllByRole('button', {
          name: `Inspect evidence for ${entry.label}`,
        }).length > 0
    )
    if (derived) {
      fireEvent.click(
        screen.getAllByRole('button', {
          name: `Inspect evidence for ${derived.label}`,
        })[0]
      )
      expect(await screen.findByLabelText('Confidence: 100%')).toBeInTheDocument()
    }
  }
)

// Opt-in acceptance talks to the current desktop, without starting another server.
// The cookie file is short-lived and never included in test output.
const cookiePath = process.env.VESTRY_MEMORY_COOKIE_FILE
const toolRunPath = process.env.VESTRY_MEMORY_TOOL_RUN
const nativeFetch = globalThis.fetch
const desktopFetch: typeof fetch = (input, init) => {
  const path = new URL(String(input), 'http://127.0.0.1:8642')
  const headers = new Headers(init?.headers)
  headers.set('Cookie', readFileSync(cookiePath!, 'utf8').trim())
  headers.set('X-Vestry-User', '1')
  return nativeFetch(`http://127.0.0.1:8642${path.pathname}${path.search}`, {
    ...init,
    headers,
  })
}

it.skipIf(!cookiePath)(
  'searches the current desktop wiki and opens the exact topic through Global Search',
  async () => {
    const { AppGlobalSearch } = await import('@/components/layout/AppGlobalSearch')
    const { MemoryManagerPage } = await import('@/pages/MemoryManagerPage')
    const { UserAuthProvider } = await import('@/contexts/UserAuthContext')
    const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
    const { MemoryRouter, Route, Routes } = await import('react-router')
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    globalThis.fetch = desktopFetch
    try {
      const catalog = await (await desktopFetch('/memory/knowledge')).json()
      const topic = catalog.pages.find((page: any) => page.title.includes('挪威'))
      expect(topic).toBeDefined()
      const params = new URLSearchParams({ q: topic.title, limit_per_entity: '3' })
      const search = await (await desktopFetch(`/search/global?${params}`)).json()
      expect(search.groups.find((group: any) => group.entity === 'memory').items[0].id).toBe(
        topic.id
      )
      expect(search.groups.some((group: any) => group.entity === 'dream')).toBe(false)
      render(
        <QueryClientProvider client={client}>
          <UserAuthProvider>
            <MemoryRouter initialEntries={['/quant']}>
              <AppGlobalSearch />
              <Routes>
                <Route path="/quant" element={<div>Overview</div>} />
                <Route path="/memory" element={<MemoryManagerPage />} />
              </Routes>
            </MemoryRouter>
          </UserAuthProvider>
        </QueryClientProvider>
      )
      fireEvent.click(screen.getByRole('button', { name: 'Search Vestry' }))
      fireEvent.change(screen.getByPlaceholderText('Search Vestry'), {
        target: { value: topic.title },
      })
      const label = await screen.findByText('Memory')
      fireEvent.click(within(label.closest('[cmdk-group]')!).getByText(topic.title))
      expect(
        await screen.findByRole('heading', { name: topic.title, level: 1 })
      ).toBeInTheDocument()
      const article = screen.getByRole('article', { name: 'Memory content' })
      expect(
        within(article).getAllByRole('button', { name: /Open source/ }).length
      ).toBeGreaterThan(0)
      expect(article.textContent).not.toContain('[cite:')
      const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' })
      fireEvent.click(within(breadcrumb).getByRole('link', { name: 'Memory' }))
      expect(await screen.findByRole('heading', { name: 'Memory', level: 1 })).toBeInTheDocument()
    } finally {
      cleanup()
      client.clear()
      globalThis.fetch = nativeFetch
    }
  },
  30_000
)

it.skipIf(!cookiePath || !toolRunPath)(
  'expands actual memory results from the desktop socket in the shared tool detail surface',
  async () => {
    const run = JSON.parse(readFileSync(toolRunPath!, 'utf8'))
    const { WebSocket: NodeWebSocket } = await import('ws')
    const { ChatWsClient } = await import('@/shared/api/ws')
    const { ChatTranscriptStore } = await import('@/pages/ChatPage/chatTranscriptStore')
    const { ToolActivityRow } = await import('@/pages/ChatPage/ThinkingBlock')
    const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
    const { MemoryRouter } = await import('react-router')
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const originalSocket = globalThis.WebSocket
    const store = new ChatTranscriptStore()
    const session = run.session_id ?? run.thread_id
    const failures: string[] = []
    let ready = false
    globalThis.WebSocket = class extends NodeWebSocket {
      constructor(_url: string | URL, protocols?: string | string[]) {
        super('ws://127.0.0.1:8642/agents/ws', protocols, {
          headers: {
            Cookie: readFileSync(cookiePath!, 'utf8').trim(),
            Origin: 'http://localhost:5173',
          },
        })
      }
    } as unknown as typeof WebSocket
    const client = new ChatWsClient({
      onSidecarEnvelope: (event) => store.ingestSidecarEnvelope(session, event),
      onCanonicalNotification: (event, seq) => store.ingestCanonical(session, event, seq),
      onReplayComplete: (seq) => {
        store.completeReplay(session, seq)
        ready = true
      },
      onSessionState: (event) => store.applySessionState(session, event),
      onProtocolViolation: (error) => failures.push(error.message),
    })
    try {
      globalThis.fetch = desktopFetch
      store.beginReplay(session)
      await client.connect(session, 0)
      await waitFor(() => expect(ready).toBe(true), { timeout: 20_000 })
      expect(failures).toEqual([])
      const items = store
        .getSnapshot(session)
        .messages.flatMap((message) =>
          (message.runTimeline ?? []).flatMap((item) =>
            item.kind === 'tool' && item.toolName.startsWith('memories_') ? [item] : []
          )
        )
      const results = run.events.filter(
        (event: any) =>
          event.method === 'vestry/tool/result' && event.params.tool_name.startsWith('memories_')
      )
      expect(results.length).toBeGreaterThan(0)
      expect(items.map((item) => item.callId).sort()).toEqual(
        results.map((event: any) => event.params.call_id).sort()
      )
      for (const item of items) {
        // Compare the visible detail with the actual persisted tool result, not a mock.
        const original = results.find((event: any) => event.params.call_id === item.callId).params
          .output
        expect(item.details?.output).toEqual(original)
        const { container } = render(
          <MemoryRouter>
            <QueryClientProvider client={queryClient}>
              <ToolActivityRow step={item.step} details={item.details} />
            </QueryClientProvider>
          </MemoryRouter>
        )
        const button = screen.getByRole('button')
        fireEvent.click(button)
        expect(button).toHaveAttribute('aria-expanded', 'true')
        const panel = document.getElementById(button.getAttribute('aria-controls')!)!
        expect(panel).toHaveAttribute('aria-hidden', 'false')
        if (item.toolName !== 'memories_read') {
          expect(within(panel).getByRole('table')).toHaveClass('vestry-data-table')
          expect(container.querySelector('.vcw-tool-result-table-surface')).not.toBeNull()
        }
        expect(panel).not.toHaveTextContent(`Completed ${item.toolName}`)
        if (item.toolName === 'memories_list') {
          for (const entry of original.entries) expect(panel).toHaveTextContent(entry.path)
          if (!original.entries.length) expect(panel).toHaveTextContent('No files found.')
          if (original.truncated) expect(panel).toHaveTextContent('More files available')
        } else if (item.toolName === 'memories_search') {
          for (const query of original.queries) expect(panel).toHaveTextContent(query)
          for (const match of original.matches) {
            expect(panel).toHaveTextContent(match.path)
            expect(panel).toHaveTextContent(String(match.match_line_number))
            expect(panel).toHaveTextContent(match.content.replace(/\s+/g, ' ').trim())
          }
          if (!original.matches.length) expect(panel).toHaveTextContent('No matches found.')
          if (original.truncated) expect(panel).toHaveTextContent('More matches available')
        } else if (item.toolName === 'memories_read') {
          expect(within(panel).getByLabelText('Memory content')).toBeInTheDocument()
          expect(panel).not.toHaveTextContent(/"timestamp"|"function_call"|"formula_ref"|"aliases"/)
          if (original.path.startsWith('sessions/')) {
            expect(within(panel).getByRole('link')).toHaveAttribute(
              'href',
              `/chat?session=${original.path.slice(9, -6)}`
            )
          }
          if (original.truncated) expect(panel).toHaveTextContent('Showing an excerpt')
        } else if (item.toolName === 'memories_add_ad_hoc_note') {
          const args = item.details?.arguments as {
            filename: string
            note: string
          }
          expect(panel).toHaveTextContent(args.filename)
          expect(panel).toHaveTextContent(args.note.replace(/\s+/g, ' ').trim())
        }
        cleanup()
      }
    } finally {
      client.close()
      cleanup()
      queryClient.clear()
      globalThis.fetch = nativeFetch
      globalThis.WebSocket = originalSocket
    }
  },
  30_000
)

it.skipIf(!cookiePath)(
  'shows the actual saved name and opens the complete memory on the existing page',
  async () => {
    const { MemoryManagerPage } = await import('@/pages/MemoryManagerPage')
    const { UserAuthProvider } = await import('@/contexts/UserAuthContext')
    const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
    const { MemoryRouter } = await import('react-router')
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    globalThis.fetch = desktopFetch
    try {
      render(
        <MemoryRouter>
          <QueryClientProvider client={client}>
            <UserAuthProvider>
              <MemoryManagerPage />
            </UserAuthProvider>
          </QueryClientProvider>
        </MemoryRouter>
      )
      const response = await desktopFetch('/memory/knowledge')
      const catalog = await response.json()
      expect(catalog.state).toBe('ready')
      const identity = catalog.pages.find((page: any) => page.body.includes('江佳骏'))
      expect(identity).toBeDefined()
      expect(identity.body).not.toContain('蒋家骏')
      const title = identity.title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      fireEvent.click(await screen.findByRole('button', { name: new RegExp(title) }))
      expect(
        await screen.findByRole('heading', { name: identity.title, level: 1 })
      ).toBeInTheDocument()
      expect(screen.getByRole('main')).toHaveTextContent('江佳骏')
      expect(screen.queryByText('Conversation memories')).not.toBeInTheDocument()
      expect(screen.getByRole('main')).not.toHaveTextContent('rollout_path:')
      fireEvent.click(screen.getByRole('button', { name: 'Open source 1' }))
      expect(await screen.findByRole('dialog')).toHaveTextContent(identity.sources[0].label)
      await waitFor(() => expect(screen.getByRole('dialog')).not.toHaveTextContent('Loading'), {
        timeout: 15_000,
      })
    } finally {
      cleanup()
      client.clear()
      globalThis.fetch = nativeFetch
    }
  },
  30_000
)

it.skipIf(!cookiePath || !toolRunPath)(
  'replays the actual desktop socket through the transport, transcript and confidence renderer',
  async () => {
    const { WebSocket: NodeWebSocket } = await import('ws')
    const { ChatWsClient } = await import('@/shared/api/ws')
    const { ChatTranscriptStore } = await import('@/pages/ChatPage/chatTranscriptStore')
    const { waitFor } = await import('@testing-library/react')
    const originalSocket = globalThis.WebSocket
    const run = JSON.parse(readFileSync(toolRunPath!, 'utf8'))
    const session = run.session_id ?? run.thread_id
    const event = run.events.find((frame: any) => frame.method === 'vestry/answer/document')
    const parsed = safeParseRuntimeStreamEvent({
      ...event.params,
      event: 'answer_document',
    })
    expect(parsed.success ? [] : parsed.error.issues).toEqual([])
    if (!parsed.success || parsed.data.event !== 'answer_document') return
    const published = parsed.data
    const store = new ChatTranscriptStore()
    const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const failures: string[] = []
    let ready = false
    globalThis.WebSocket = class extends NodeWebSocket {
      constructor(_url: string | URL, protocols?: string | string[]) {
        super('ws://127.0.0.1:8642/agents/ws', protocols, {
          headers: {
            Cookie: readFileSync(cookiePath!, 'utf8').trim(),
            Origin: 'http://localhost:5173',
          },
        })
      }
    } as unknown as typeof WebSocket
    const client = new ChatWsClient({
      onSidecarEnvelope: (event) => store.ingestSidecarEnvelope(session, event),
      onCanonicalNotification: (event, seq) => store.ingestCanonical(session, event, seq),
      onReplayComplete: (seq) => {
        store.completeReplay(session, seq)
        ready = true
      },
      onSessionState: (event) => store.applySessionState(session, event),
      onProtocolViolation: (error) => failures.push(error.message),
    })
    try {
      globalThis.fetch = desktopFetch
      store.beginReplay(session)
      await client.connect(session, 0)
      await waitFor(() => expect(ready).toBe(true), { timeout: 20_000 })
      expect(failures).toEqual([])
      const answer = store.getSnapshot(session).messages.find((message) => message.document)
      expect(answer?.document).toEqual(published.document)
      expect(answer?.attribution).toEqual(published.attribution)
      expect(answer?.memoryCitation).toEqual(published.final_response_identity.memory_citation)
      expect(answer?.memoryCitation?.entries.length).toBeGreaterThan(0)
      render(
        <AttributedAnswerRenderer
          source={{
            kind: 'canonical',
            itemId: answer!.answerItemId!,
            revealOrigin: 'immediate',
            document: answer!.document!,
            attribution: answer!.attribution!,
          }}
        />
      )
      const derived = answer!.attribution!.evidence.find(
        (entry: any) =>
          entry.kind === 'calculation' &&
          screen.queryAllByRole('button', {
            name: `Inspect evidence for ${entry.label}`,
          }).length > 0
      )
      if (derived) {
        fireEvent.click(
          screen.getAllByRole('button', {
            name: `Inspect evidence for ${derived.label}`,
          })[0]
        )
        expect(await screen.findByLabelText('Confidence: 100%')).toBeInTheDocument()
      }
      cleanup()
      const { StructuredStrategistRow } = await import('@/pages/ChatPage/StructuredStrategistRow')
      const { MemoryRouter } = await import('react-router')
      const { UserAuthProvider } = await import('@/contexts/UserAuthContext')
      render(
        <MemoryRouter>
          <QueryClientProvider client={queryClient}>
            <UserAuthProvider>
              <StructuredStrategistRow msg={answer!} onToolPermissionDecision={() => {}} />
            </UserAuthProvider>
          </QueryClientProvider>
        </MemoryRouter>
      )
      expect(document.querySelector('[data-memory-source]')).toBeNull()
      expect(document.querySelector('[data-conversation-source]')).toBeNull()
      cleanup()
      const { collectChatSources } = await import('@/pages/ChatPage/chatSources')
      const { ChatCsvPreviewProvider } = await import('@/pages/ChatPage/ChatCsvPreview')
      const entries = collectChatSources([answer!])
      expect(entries.some((entry) => entry.kind === 'memory' && entry.body)).toBe(true)
      render(
        <MemoryRouter>
          <QueryClientProvider client={queryClient}>
            <UserAuthProvider>
              <ChatCsvPreviewProvider sessionId={session} sourceEntries={entries}>
                <p>Actual answer sources</p>
              </ChatCsvPreviewProvider>
            </UserAuthProvider>
          </QueryClientProvider>
        </MemoryRouter>
      )
      fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
      fireEvent.click(screen.getByRole('button', { name: 'View all' }))
      expect(screen.queryByLabelText('Memory content')).not.toBeInTheDocument()
      const titleResponse = await desktopFetch('/agents/session-titles', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_ids: answer!.memoryCitation!.rollout_ids }),
      })
      const titleMap = (await titleResponse.json()).titles
      await waitFor(() => {
        for (const id of answer!.memoryCitation!.rollout_ids) {
          expect(screen.getByRole('button', { name: titleMap[id] })).not.toHaveClass('rounded-full')
        }
      })
      const topic = entries.find((entry) => entry.kind === 'memory' && entry.body)!
      fireEvent.click(screen.getByRole('button', { name: topic.title! }))
      expect(screen.getByRole('article', { name: 'Source details' })).toHaveTextContent(
        topic.title!
      )
      expect(screen.getByLabelText('Memory content').textContent?.trim()).toBeTruthy()
      expect(screen.getByLabelText('Memory content')).not.toHaveTextContent(
        /"timestamp"|"formula_ref"/
      )
    } finally {
      client.close()
      cleanup()
      queryClient.clear()
      globalThis.fetch = nativeFetch
      globalThis.WebSocket = originalSocket
    }
  },
  30_000
)
