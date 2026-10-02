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
    const derived = parsed.data.attribution.evidence.find((entry: any) =>
      entry.kind === 'calculation' && screen.queryAllByRole('button', {
        name: `Inspect evidence for ${entry.label}`,
      }).length > 0
    )
    expect(derived).toBeDefined()
    fireEvent.click(screen.getAllByRole('button', { name: `Inspect evidence for ${derived!.label}` })[0])
    expect(await screen.findByLabelText('Confidence: 100%')).toBeInTheDocument()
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
  return nativeFetch(`http://127.0.0.1:8642${path.pathname}${path.search}`, {
    ...init,
    headers,
  })
}

it.skipIf(!cookiePath || !toolRunPath)(
  'expands actual memory results from the desktop socket in the shared tool detail surface',
  async () => {
    const run = JSON.parse(readFileSync(toolRunPath!, 'utf8'))
    const { WebSocket: NodeWebSocket } = await import('ws')
    const { ChatWsClient } = await import('@/shared/api/ws')
    const { ChatTranscriptStore } = await import('@/pages/ChatPage/chatTranscriptStore')
    const { ToolActivityRow } = await import('@/pages/ChatPage/ThinkingBlock')
    const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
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
          <QueryClientProvider client={queryClient}>
            <ToolActivityRow step={item.step} details={item.details} />
          </QueryClientProvider>
        )
        const button = screen.getByRole('button')
        fireEvent.click(button)
        expect(button).toHaveAttribute('aria-expanded', 'true')
        const panel = document.getElementById(button.getAttribute('aria-controls')!)!
        expect(panel).toHaveAttribute('aria-hidden', 'false')
        expect(within(panel).getByRole('table')).toHaveClass('vestry-data-table')
        expect(container.querySelector('.vcw-tool-result-table-surface')).not.toBeNull()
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
          expect(panel).toHaveTextContent(original.path)
          expect(panel).toHaveTextContent(`From line ${original.start_line_number}`)
          expect(panel).toHaveTextContent(original.content.replace(/\s+/g, ' ').trim())
          if (original.truncated) expect(panel).toHaveTextContent('Content truncated')
        } else if (item.toolName === 'memories_add_ad_hoc_note') {
          const args = item.details?.arguments as { filename: string; note: string }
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
      const updates = await screen.findByRole('region', { name: 'Memory updates' })
      const note = await within(updates).findByRole(
        'button',
        { name: /记住我叫蒋家骏/i },
        { timeout: 15_000 }
      )
      await waitFor(() => expect(note).toHaveTextContent('蒋家骏'))
      const history = await screen.findByRole('region', { name: 'Conversation memories' })
      expect(history).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: /Memory summary/ }))
      await waitFor(() => expect(screen.getByRole('dialog')).toHaveTextContent('江佳骏'), {
        timeout: 15_000,
      })
      expect(screen.getByRole('dialog')).not.toHaveTextContent('rollout_path:')
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close' }))
      fireEvent.click(note)
      await waitFor(() => expect(screen.getByRole('dialog')).toHaveTextContent('蒋家骏'), {
        timeout: 15_000,
      })
      expect(screen.getByRole('dialog')).not.toHaveTextContent('rollout_path:')
      expect(screen.getByRole('dialog')).not.toHaveTextContent('user-name-jiang-jiajun.md')
      expect(
        screen.getByRole('dialog').querySelector('a[href*="def96348-fc96-4f2e-8283-0333293c491a"]')
      ).not.toBeNull()
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close' }))
      fireEvent.click(await within(history).findByRole('button', { name: /蒋家骏姓名记忆/ }))
      await waitFor(() => expect(screen.getByRole('dialog')).toHaveTextContent('江佳骏'), {
        timeout: 15_000,
      })
      // Native V2 history retains the actual correction and file operations;
      // only its machine header is omitted from the existing detail view.
      expect(screen.getByRole('dialog')).not.toHaveTextContent('rollout_path:')
      expect(screen.getByRole('dialog')).toHaveTextContent('user-name-jiang-jiajun.md')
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
    const parsed = safeParseRuntimeStreamEvent({ ...event.params, event: 'answer_document' })
    expect(parsed.success ? [] : parsed.error.issues).toEqual([])
    if (!parsed.success || parsed.data.event !== 'answer_document') return
    const published = parsed.data
    const store = new ChatTranscriptStore()
    const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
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
      expect(answer?.attribution?.assessments.length).toBeGreaterThan(0)
      expect(answer?.document).toEqual(published.document)
      expect(answer?.attribution).toEqual(published.attribution)
      expect(answer?.memoryCitation).toEqual(published.final_response_identity.memory_citation)
      expect(answer?.memoryCitation?.rollout_ids.length).toBeGreaterThan(0)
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
      const derived = answer!.attribution!.evidence.find((entry: any) =>
        entry.kind === 'calculation' && screen.queryAllByRole('button', {
          name: `Inspect evidence for ${entry.label}`,
        }).length > 0
      )
      expect(derived).toBeDefined()
      fireEvent.click(screen.getAllByRole('button', { name: `Inspect evidence for ${derived!.label}` })[0])
      expect(await screen.findByLabelText('Confidence: 100%')).toBeInTheDocument()
      cleanup()
      const { StructuredStrategistRow } = await import('@/pages/ChatPage/StructuredStrategistRow')
      const { MemoryRouter } = await import('react-router')
      render(
        <MemoryRouter>
          <QueryClientProvider client={queryClient}>
            <StructuredStrategistRow msg={answer!} onToolPermissionDecision={() => {}} />
          </QueryClientProvider>
        </MemoryRouter>
      )
      const links = await screen.findAllByRole('link', { name: /^Past conversation(?: \d+)?$/ })
      expect(links.map((link) => link.getAttribute('href')).sort()).toEqual(
        answer!.memoryCitation!.rollout_ids.map((id) => `/chat?session=${id}`).sort()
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
