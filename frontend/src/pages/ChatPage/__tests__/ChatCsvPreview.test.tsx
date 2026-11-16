import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { customFetchBlob } from '@/shared/api/fetcher'
import { act, fireEvent, screen, render as testingRender, waitFor, within } from '@testing-library/react'
import { type ReactElement, StrictMode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatCsvPreviewProvider, CsvPreviewButton } from '../ChatCsvPreview'
import { SteeringUserMessageBubble, TranscriptRow } from '../TranscriptRow'

const render = (ui: ReactElement) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Number.POSITIVE_INFINITY } } })
  return testingRender(ui, { wrapper: ({ children }) => (
    <QueryClientProvider client={client}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>
  ) })
}

// jsdom has no module workers. Keep real decoding/workbook conversion here;
// parseCsvWorkbook.test.ts independently exercises the worker transport lifecycle.
vi.mock('@/components/ledger-spreadsheet/parseCsvWorkbook', async () => {
  const { csvWorkbook, decodeCsv } = await import('@/components/ledger-spreadsheet/csvWorkbook')
  return {
    parseCsvWorkbook: async (bytes: ArrayBuffer, id: string, name: string, signal: AbortSignal) => {
      signal.throwIfAborted()
      const text = decodeCsv(new Uint8Array(bytes))
      return { ok: true, text, csv: csvWorkbook(text, id, name) }
    },
  }
})

vi.mock('@/shared/api/fetcher', () => ({ customFetchBlob: vi.fn() }))
vi.mock('@/components/ledger-spreadsheet/LedgerWorkbook', () => ({
  default: ({ initialData, editable }: { initialData: unknown; editable: boolean }) => (
    <pre data-testid="excel-workbook" data-editable={editable}>
      {JSON.stringify(initialData)}
    </pre>
  ),
}))

const file: ChatFileAttachment = {
  id: 'file-1',
  name: '流水.csv',
  mediaType: 'text/csv',
  sourceId: 'attachment:file-1',
  relativePath: 'attachments/file-1.csv',
  sha256: 'a'.repeat(64),
  byteLength: 18,
  contentHref: '/agents/sessions/session-1/attachments/file-1/content',
}
const content = (text: string) =>
  ({ arrayBuffer: async () => new TextEncoder().encode(text).buffer }) as Blob

beforeEach(() => {
  vi.mocked(customFetchBlob).mockReset()
})

afterEach(() => vi.unstubAllGlobals())

describe('Chat CSV preview', () => {
  it('preserves measured controls and pane width across pointer-down, drag, and close', async () => {
    const observers = new Map<Element, ResizeObserverCallback>()
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(private callback: ResizeObserverCallback) {}
        observe(element: Element) {
          observers.set(element, this.callback)
        }
        unobserve(element: Element) {
          observers.delete(element)
        }
        disconnect() {
          for (const [element, callback] of observers) {
            if (callback === this.callback) observers.delete(element)
          }
        }
      }
    )
    const resize = (element: Element, width: number, height: number) => {
      act(() =>
        observers.get(element)!(
          [
            {
              target: element,
              borderBoxSize: [{ inlineSize: width, blockSize: height }],
              contentRect: { width, height },
            } as ResizeObserverEntry,
          ],
          {} as ResizeObserver
        )
      )
    }
    const { container } = render(
      <StrictMode>
        <ChatCsvPreviewProvider sessionId="geometry">
          <p>Chat</p>
          <CsvPreviewButton file={file} />
        </ChatCsvPreviewProvider>
      </StrictMode>
    )
    // Real ResizeObserver delivers after commit. No synchronous DOM geometry
    // is supplied: the entry is the source of layout dimensions (ASAR RV/LV).
    resize(container.querySelector('.cw-split')!, 0, 0)
    resize(container.querySelector('.cw-split')!, 1000, 600)
    resize(container.querySelector('.cw-panel-actions')!, 70, 46)
    expect(container.querySelector('.cw-chat-header .cw-header-spacer')).toBeNull()
    expect(container.querySelector('.cw-header-slot')).toContainElement(
      container.querySelector('.cw-panel-actions') as HTMLElement
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open side panel' }))
    const panel = screen.getByRole('complementary', { name: 'Artifacts' })
    await waitFor(() => expect(panel).toHaveStyle({ width: '440px' }))
    vi.mocked(customFetchBlob).mockResolvedValue(content('amount\n42\n'))
    fireEvent.click(screen.getByRole('button', { name: `Preview ${file.name}` }))
    await waitFor(() => expect(panel).toHaveStyle({ width: '640px' }))
    const divider = screen.getByRole('separator', { name: 'Resize workspace panes' })
    await waitFor(() => expect(divider).toHaveAttribute('aria-valuenow', '640'))
    // Container resize updates the existing divider's bounds and preserves
    // the normalized width selected by the user.
    resize(container.querySelector('.cw-split')!, 1200, 600)
    await waitFor(() => expect(divider).toHaveAttribute('aria-valuemax', '880'))
    await waitFor(() =>
      expect(Number(divider.getAttribute('aria-valuenow'))).toBeCloseTo(817.7778, 3)
    )
    resize(container.querySelector('.cw-split')!, 1000, 600)
    await waitFor(() => expect(divider).toHaveAttribute('aria-valuenow', '640'))
    fireEvent.pointerDown(divider, { button: 0, clientX: 360 })
    expect(panel).toHaveAttribute('aria-hidden', 'false')
    expect(panel).toHaveStyle({ width: '640px' })
    fireEvent.pointerUp(window, { clientX: 360 })
    expect(panel).toHaveAttribute('aria-hidden', 'false')
    fireEvent.pointerDown(divider, { button: 0, clientX: 360 })
    fireEvent.pointerMove(window, { clientX: 370 })
    fireEvent.pointerUp(window, { clientX: 370 })
    await waitFor(() => expect(panel).toHaveStyle({ width: '630px' }))
    await waitFor(() => expect(divider).toHaveAttribute('aria-valuenow', '630'))
    // A second gesture must start at 630, not at the original 640 snapshot.
    fireEvent.pointerDown(divider, { button: 0, clientX: 370 })
    fireEvent.pointerMove(window, { clientX: 360 })
    fireEvent.pointerUp(window, { clientX: 360 })
    await waitFor(() => expect(panel).toHaveStyle({ width: '640px' }))
    await waitFor(() => expect(divider).toHaveAttribute('aria-valuenow', '640'))
    // One continuous gesture can cross collapse and return without losing
    // capture or replacing the divider. ASAR retains it while resizing.
    fireEvent.pointerDown(divider, { button: 0, clientX: 360 })
    fireEvent.pointerMove(window, { clientX: 841 })
    expect(panel).toHaveAttribute('aria-hidden', 'true')
    expect(divider.isConnected).toBe(true)
    fireEvent.pointerMove(window, { clientX: 370 })
    expect(panel).toHaveAttribute('aria-hidden', 'false')
    fireEvent.pointerMove(window, { clientX: 0 })
    expect(panel).toHaveAttribute('data-full', 'true')
    fireEvent.pointerMove(window, { clientX: 370 })
    expect(panel).toHaveAttribute('data-full', 'false')
    fireEvent.pointerUp(window, { clientX: 370 })
    await waitFor(() => expect(panel).toHaveStyle({ width: '630px' }))
    resize(container.querySelector('.cw-panel-actions')!, 86, 46)
    await waitFor(() =>
      expect(panel.querySelector('.cw-header-spacer')).toHaveStyle({ width: '86px' })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Close CSV preview' }))
    expect(container.querySelector('.cw-header-slot')).toContainElement(
      container.querySelector('.cw-panel-actions') as HTMLElement
    )
    expect(container.querySelector('.cw-chat-header .cw-header-spacer')).toBeNull()
  })

  it('keeps the same focused panel toggle through opening and closing', () => {
    render(
      <ChatCsvPreviewProvider sessionId="one">
        <p>Chat</p>
      </ChatCsvPreviewProvider>
    )
    const toggle = screen.getByRole('button', { name: 'Open side panel' })
    toggle.focus()
    fireEvent.click(toggle)
    expect(screen.getByRole('button', { name: 'Close CSV preview' })).toBe(toggle)
    expect(toggle).toHaveFocus()
    fireEvent.click(toggle)
    expect(screen.getByRole('button', { name: 'Open side panel' })).toBe(toggle)
    expect(toggle).toHaveFocus()
  })

  it('keeps workspace controls inside the content surface and separates artifacts from cited sources', () => {
    render(
      <>
        <header data-testid="app-toolbar">Existing spending toolbar</header>
        <main data-testid="white-content">
          <ChatCsvPreviewProvider
            sessionId="one"
            files={[file]}
            sourceEntries={[
              { url: 'https://example.com/reference', domain: 'example.com', title: 'Reference' },
            ]}
          >
            <p>The conversation remains visible</p>
          </ChatCsvPreviewProvider>
        </main>
      </>
    )
    expect(within(screen.getByTestId('app-toolbar')).queryByRole('button')).toBeNull()
    expect(
      within(screen.getByTestId('white-content')).getByRole('button', {
        name: 'Environment and sources',
      })
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Share conversation' })).toBeNull()
    expect(screen.queryByText('Copy conversation')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Chat view menu' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open side panel' }))
    const panel = screen.getByRole('complementary', { name: 'Artifacts' })
    expect(within(panel).getByRole('button', { name: '流水.csv' })).toBeInTheDocument()
    expect(within(panel).queryByRole('link', { name: /Reference/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
    fireEvent.click(screen.getByRole('button', { name: /Web/ }))
    expect(screen.getByRole('link', { name: /Reference/ })).toHaveAttribute(
      'href',
      'https://example.com/reference'
    )
    expect(screen.getByText('The conversation remains visible')).toBeInTheDocument()
    expect(within(panel).getByRole('tablist', { name: 'File tabs' })).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Close CSV preview' })).toBeNull()
  })

  it('groups artifacts separately and keeps the shared Selection surface', () => {
    render(
      <ChatCsvPreviewProvider sessionId="one" files={[file]}>
        <p>Chat</p>
      </ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
    expect(screen.queryByText('Environment')).not.toBeInTheDocument()
    expect(screen.queryByText('Vestry Runtime')).not.toBeInTheDocument()
    expect(screen.queryByText('Current session')).not.toBeInTheDocument()
    expect(screen.getByText('Sources')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Environment', exact: true })).toBeNull()
    expect(screen.getByRole('button', { name: 'Artifacts', exact: true })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.queryByRole('button', { name: 'View all' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sources', exact: true })).toBeNull()
  })
  it('leaves an empty source section blank in the summary and browse panel', () => {
    render(
      <ChatCsvPreviewProvider sessionId="empty">
        <p>Chat</p>
      </ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
    expect(screen.queryByText('No sources yet')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'View all' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open side panel' }))
    expect(screen.getByRole('tabpanel').querySelector('.cw-file-content')).toBeEmptyDOMElement()
  })

  it('retains the summary motion layer while closed and reverses without remounting', () => {
    render(
      <ChatCsvPreviewProvider sessionId="one" files={[file]}>
        <p>Chat</p>
      </ChatCsvPreviewProvider>
    )
    const trigger = screen.getByRole('button', { name: 'Environment and sources' })
    const summary = document.getElementById(trigger.getAttribute('aria-controls')!)!
    expect(summary).toHaveAttribute('inert')
    expect(summary).toHaveAttribute('aria-hidden', 'true')
    fireEvent.click(trigger)
    expect(screen.getByRole('region', { name: 'Environment and sources' })).toBe(summary)
    expect(summary).not.toHaveAttribute('inert')
    fireEvent.click(trigger)
    expect(summary).toHaveAttribute('inert')
    fireEvent.click(trigger)
    expect(screen.getByRole('region', { name: 'Environment and sources' })).toBe(summary)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(summary).toHaveAttribute('aria-hidden', 'true')
  })

  it('opens the existing workbook from a transcript attachment and closes with Escape', async () => {
    vi.mocked(customFetchBlob).mockResolvedValue(content('name,id\nAlice,000123'))
    render(
      <ChatCsvPreviewProvider sessionId="session-1">
        <TranscriptRow
          msg={{
            id: 1,
            role: 'user',
            content: '',
            timestamp: '',
            files: [file],
          }}
        />
      </ChatCsvPreviewProvider>
    )
    expect(customFetchBlob).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Open 流水.csv' }))
    expect(await screen.findByTestId('excel-workbook')).toHaveAttribute('data-editable', 'false')
    expect(screen.getByTestId('excel-workbook')).toHaveTextContent('000123')
    expect(customFetchBlob).toHaveBeenCalledWith(
      file.contentHref,
      { sha256: file.sha256, byteLength: file.byteLength },
      {},
      expect.any(AbortSignal)
    )
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
  })

  it('opens steering-message CSVs and closes when switching chats', async () => {
    vi.mocked(customFetchBlob).mockResolvedValue(content('a,b'))
    const child = (
      <SteeringUserMessageBubble
        item={{
          kind: 'steering_user_message',
          itemId: 'steer',
          targetTurnId: 'turn',
          clientUserMessageId: 'client',
          content: '',
          status: 'accepted',
          files: [file],
        }}
      />
    )
    const { rerender } = render(
      <ChatCsvPreviewProvider sessionId="one">{child}</ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open 流水.csv' }))
    await screen.findByTestId('excel-workbook')
    rerender(<ChatCsvPreviewProvider sessionId="two">{child}</ChatCsvPreviewProvider>)
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(vi.mocked(customFetchBlob).mock.calls[0][3]?.aborted).toBe(true)
  })

  it('keeps only the selected file and ignores a late response from the previous file', async () => {
    let resolveFirst!: (blob: Blob) => void
    vi.mocked(customFetchBlob)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          resolveFirst = resolve
        })
      )
      .mockResolvedValueOnce(content('second,file'))
    render(
      <ChatCsvPreviewProvider sessionId="one">
        <CsvPreviewButton file={file} />
        <CsvPreviewButton file={{ ...file, id: 'file-2', name: 'second.csv' }} />
      </ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Preview 流水.csv' }))
    fireEvent.click(screen.getByRole('button', { name: 'Preview second.csv' }))
    expect(await screen.findByTestId('excel-workbook')).toHaveTextContent('second')
    resolveFirst(content('stale,file'))
    await waitFor(() => expect(screen.getByTestId('excel-workbook')).not.toHaveTextContent('stale'))
    expect(screen.getAllByRole('complementary')).toHaveLength(1)
    expect(vi.mocked(customFetchBlob).mock.calls[0][3]?.aborted).toBe(true)
  })

  it('offers retry on a failed read and uses the same attachment', async () => {
    vi.mocked(customFetchBlob)
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(content('ok'))
    render(
      <ChatCsvPreviewProvider sessionId="one">
        <CsvPreviewButton file={file} />
      </ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Preview 流水.csv' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not preview')
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('excel-workbook')).toHaveTextContent('ok')
    fireEvent.click(screen.getByRole('button', { name: 'Close CSV preview' }))
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
  })

  it('offers the PDF workspace while leaving unsupported attachments unopened', () => {
    render(
      <ChatCsvPreviewProvider sessionId="one">
        <CsvPreviewButton file={{ ...file, name: 'notes.pdf', mediaType: 'application/pdf' }} />
        <CsvPreviewButton file={{ ...file, name: 'notes.txt', mediaType: 'text/plain' }} />
      </ChatCsvPreviewProvider>
    )
    expect(screen.getByRole('button', { name: 'Preview notes.pdf' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Preview notes.txt' })).not.toBeInTheDocument()
  })
  it('retains tabs when hiding the dock and supports adjacent selection and closing', async () => {
    vi.mocked(customFetchBlob).mockResolvedValue(content('a,b'))
    const second = { ...file, id: 'second', name: 'second.csv' }
    render(
      <ChatCsvPreviewProvider sessionId="one" files={[file, second]}>
        <CsvPreviewButton file={file} />
        <CsvPreviewButton file={second} />
      </ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Preview 流水.csv' }))
    await screen.findByTestId('excel-workbook')
    fireEvent.click(screen.getByRole('button', { name: 'Preview second.csv' }))
    expect(screen.getAllByRole('tab')).toHaveLength(2)
    fireEvent.keyDown(screen.getByRole('tab', { name: 'second.csv' }), {
      key: 'ArrowLeft',
    })
    expect(screen.getByRole('tab', { name: '流水.csv' })).toHaveAttribute('aria-selected', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Expand panel' }))
    expect(screen.getByRole('button', { name: 'Restore split' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    const scroller = screen.getByRole('tablist', { name: 'File tabs' }).closest('.cw-tabs')!
    scroller.scrollLeft = 84
    fireEvent.scroll(scroller)
    fireEvent.click(screen.getByRole('button', { name: 'Close CSV preview' }))
    await waitFor(() => expect(document.querySelector('.cw-tabs')).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Open side panel' }))
    expect(screen.getByRole('tablist', { name: 'File tabs' }).closest('.cw-tabs')?.scrollLeft).toBe(
      84
    )
    expect(screen.getAllByRole('tab')).toHaveLength(2)
    fireEvent.click(screen.getByRole('button', { name: 'Close 流水.csv tab' }))
    expect(screen.getByRole('tab', { name: 'second.csv' })).toHaveAttribute('aria-selected', 'true')
  })

  it('opens real sources from the summary and can view raw CSV without coercing cells', async () => {
    vi.mocked(customFetchBlob).mockResolvedValue(content('name,id\nAlice,000123'))
    render(
      <ChatCsvPreviewProvider sessionId="session-real" files={[file]}>
        <div>Chat</div>
      </ChatCsvPreviewProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
    expect(screen.queryByText('Vestry Runtime')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: file.name }))
    await screen.findByTestId('excel-workbook')
    expect(screen.queryByRole('region', { name: 'Environment and sources' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'View source' }))
    expect(screen.queryByTestId('excel-workbook')).not.toBeInTheDocument()
    expect(screen.getByText(/Alice,000123/)).toBeInTheDocument()

  })
})
