import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { $getRoot, COMMAND_PRIORITY_CRITICAL, getNearestEditorFromDOMNode } from 'lexical'
import { MemoryRouter } from 'react-router'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import { useEffect, useState } from 'react'
import { ChatInput as ControlledChatInput } from '../ChatInput'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'input-test' }, status: 'authed' }),
}))

type InputProps = Omit<
  React.ComponentProps<typeof ControlledChatInput>,
  'images' | 'setImages' | 'files' | 'setFiles'
>
function ChatInput(props: InputProps) {
  const [input, setInput] = useState(props.input)
  const [mentions, setMentions] = useState(props.mentions)
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [files, setFiles] = useState<ChatFileAttachment[]>([])
  useEffect(() => setInput(props.input), [props.input])
  useEffect(() => setMentions(props.mentions), [props.mentions])
  return (
    <ControlledChatInput
      {...props}
      input={input}
      mentions={mentions}
      setInput={(value) => {
        setInput(value)
        props.setInput(value)
      }}
      setMentions={(value) => {
        setMentions(value)
        props.setMentions?.(value)
      }}
      images={images}
      setImages={setImages}
      files={files}
      setFiles={setFiles}
      handleSend={(payload) => {
        props.handleSend(payload)
        if (!props.isEditingMessage) {
          setInput('')
          props.setInput('')
          setMentions([])
          setImages([])
          setFiles([])
        }
      }}
    />
  )
}
import { CHAT_MENTION_KEY_COMMAND_PRIORITY } from '../mentions/AccountMentionPlugin'

const uploadChatAttachmentMock = vi.hoisted(() =>
  vi.fn(async (_session: string, file: File) => ({
    id: `attachment-${file.name}`,
    name: file.name,
    mediaType: file.type,
    byteLength: file.size,
    sourceId: `source-${file.name}`,
    relativePath: file.name,
    sha256: 'a'.repeat(64),
    contentHref: `/attachments/${file.name}`,
  }))
)
const discardChatAttachmentMock = vi.hoisted(() => vi.fn().mockResolvedValue(undefined))
const discardChatAttachmentsMock = vi.hoisted(() => vi.fn().mockResolvedValue(undefined))

vi.mock('@/shared/api/chatAttachments', () => ({
  uploadChatAttachment: uploadChatAttachmentMock,
  discardChatAttachment: discardChatAttachmentMock,
  discardChatAttachments: discardChatAttachmentsMock,
}))

vi.mock('@/shared/api', () => ({
  useListAccountsAccountsGet: () => ({ data: { data: [] } }),
}))

const rangeRectDescriptor = Object.getOwnPropertyDescriptor(
  Range.prototype,
  'getBoundingClientRect'
)

beforeAll(() => {
  Object.defineProperty(Range.prototype, 'getBoundingClientRect', {
    configurable: true,
    value: () => new DOMRect(),
  })
})

afterAll(() => {
  if (rangeRectDescriptor) {
    Object.defineProperty(Range.prototype, 'getBoundingClientRect', rangeRectDescriptor)
  } else {
    Reflect.deleteProperty(Range.prototype, 'getBoundingClientRect')
  }
})

function renderChatInput(overrides: Partial<React.ComponentProps<typeof ChatInput>> = {}) {
  const props: React.ComponentProps<typeof ChatInput> = {
    sessionId: 'session-chat-input',
    input: 'hello',
    setInput: vi.fn(),
    mentions: [],
    setMentions: vi.fn(),
    isProcessing: false,
    handleSend: vi.fn(),
    model: 'reasoning',
    onModelChange: vi.fn(),
    ...overrides,
  }

  const queryClient = new QueryClient()
  render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>
        <ChatInput {...props} />
      </QueryClientProvider>
    </MemoryRouter>
  )
  return props
}

describe('ChatInput', () => {
  it('keeps transport recovery out of the composer', () => {
    renderChatInput({
      turnQueue: {
        activeTurnId: null,
        startPending: true,
        pendingSteers: 0,
        queuedMessages: 0,
        interruptPending: false,
        pausedReason: null,
        supported: true,
        unsupportedReason: null,
        items: [
          {
            delivery: 'pendingStart',
            pausedReason: null,
            submission: {
              clientUserMessageId: 'unknown',
              query: 'uncertain input',
              mentions: [],
              model: 'reasoning',
              effort: 'high',
            },
          },
        ],
      },
    })
    expect(screen.queryByLabelText('Queued chat inputs')).not.toBeInTheDocument()
  })
  it('clears the visible follow-up editor when the first message consumes the welcome draft', async () => {
    function FirstTurn() {
      const [sent, setSent] = useState(false)
      const [input, setInput] = useState('hi')
      useEffect(() => {
        if (sent) setInput('')
      }, [sent])
      return (
        <ControlledChatInput
          key={sent ? 'follow-up' : 'welcome'}
          composerPlaceholderVariant={sent ? 'followUp' : 'welcome'}
          input={input}
          setInput={setInput}
          mentions={[]}
          setMentions={vi.fn()}
          images={[]}
          setImages={vi.fn()}
          files={[]}
          setFiles={vi.fn()}
          isProcessing={false}
          handleSend={() => setSent(true)}
          model="reasoning"
          onModelChange={vi.fn()}
        />
      )
    }

    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <FirstTurn />
        </QueryClientProvider>
      </MemoryRouter>
    )
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveTextContent('hi'))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    })
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    expect(screen.getByRole('textbox').textContent).toBe('')
  })

  it('accepts the same text inserted again after clearing a submitted draft', async () => {
    const props = renderChatInput({ input: '' })
    const textbox = screen.getByRole('textbox')
    const editor = getNearestEditorFromDOMNode(textbox)!
    const send = screen.getByRole('button', { name: 'Send message' })
    for (let submission = 1; submission <= 2; submission++) {
      await act(async () => {
        editor.update(() => $getRoot().selectEnd().insertText('hi'))
      })
      expect(send, `submission ${submission}`).toBeEnabled()
      await act(async () => {
        fireEvent.click(send)
      })
      expect(props.handleSend).toHaveBeenCalledTimes(submission)
      expect(textbox.textContent).toBe('')
    }
  })

  it('keeps the draft when sending is disabled after a history failure', async () => {
    const props = renderChatInput({ sendDisabled: true })
    const editor = screen.getByRole('textbox')
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    await waitFor(() => expect(editor).toHaveTextContent('hello'))
    fireEvent.keyDown(editor, { key: 'Enter' })
    expect(props.handleSend).not.toHaveBeenCalled()
    expect(props.setInput).not.toHaveBeenCalledWith('')
    expect(editor).toHaveTextContent('hello')
  })
  it('toggles the mention menu closed and open again with the same plus button', async () => {
    renderChatInput({ input: '' })
    const user = userEvent.setup()
    const button = screen.getByRole('button', { name: 'Add files or mentions' })
    await user.click(button)
    expect(await screen.findByRole('listbox', { name: 'Mention' })).toBeInTheDocument()
    expect(button).toHaveAttribute('aria-expanded', 'true')
    await user.click(button)
    await waitFor(() =>
      expect(screen.queryByRole('listbox', { name: 'Mention' })).not.toBeInTheDocument()
    )
    expect(button).toHaveAttribute('aria-expanded', 'false')
    await user.click(button)
    expect(await screen.findByRole('listbox', { name: 'Mention' })).toBeInTheDocument()
  })

  it('exposes active mention selection to the editor and clears it on outside dismissal', async () => {
    renderChatInput({ input: '' })
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    const list = await screen.findByRole('listbox', { name: 'Mention' })
    const editor = screen.getByRole('textbox')
    expect(editor).toHaveAttribute('aria-controls', list.id)
    expect(editor).toHaveAttribute('aria-expanded', 'true')
    const selected = list.querySelector('[aria-selected="true"]')
    expect(editor).toHaveAttribute('aria-activedescendant', selected?.id)
    fireEvent.pointerDown(document.body)
    await waitFor(() =>
      expect(screen.queryByRole('listbox', { name: 'Mention' })).not.toBeInTheDocument()
    )
    expect(editor).not.toHaveAttribute('aria-activedescendant')
    expect(screen.getByRole('button', { name: 'Add files or mentions' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
  })

  it('keeps keyboard highlight through successive editor key events and selects without sending', async () => {
    const props = renderChatInput({ input: '' })
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    const menu = await screen.findByRole('listbox', { name: 'Mention' })
    const options = within(menu).getAllByRole('option')
    expect(screen.getByRole('textbox')).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('listbox', { name: 'Mention' })).toBeInTheDocument()
    expect(options[1]).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{ArrowDown}')
    expect(options[2]).toHaveAttribute('aria-selected', 'true')
    const editor = screen.getByRole('textbox')
    expect(editor).toHaveAttribute('aria-activedescendant', options[2].id)
    await user.keyboard('{Enter}')
    await waitFor(() => expect(props.setMentions).toHaveBeenCalled())
    expect(props.handleSend).not.toHaveBeenCalled()
    expect(screen.queryByRole('listbox', { name: 'Mention' })).not.toBeInTheDocument()
  })

  it('does not select a menu item while confirming IME composition', async () => {
    const props = renderChatInput({ input: '' })
    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    await screen.findByRole('listbox', { name: 'Mention' })
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter', isComposing: true })
    expect(props.handleSend).not.toHaveBeenCalled()
    expect(props.setMentions).not.toHaveBeenCalled()
    expect(screen.getByRole('listbox', { name: 'Mention' })).toBeInTheDocument()
  })

  it('shows the drop target in the main container outside the composer and attaches once', async () => {
    render(<main data-testid="drop-main" />)
    const main = screen.getByTestId('drop-main')
    const props = renderChatInput({ input: '', dropOverlayContainer: main })
    const button = screen.getByRole('button', { name: 'Add files or mentions' })
    const shell = button.closest('[data-chat-input-mode]') as HTMLElement
    const file = new File(['image'], 'receipt.png', { type: 'image/png' })
    const dataTransfer = { types: ['Files'], files: [file], items: [], dropEffect: 'none' }
    fireEvent.dragEnter(document.body, { dataTransfer })
    expect(screen.getByRole('status')).toHaveTextContent('Drop to attach')
    expect(screen.getByRole('status').parentElement).toBe(main)
    expect(shell).not.toContainElement(screen.getByRole('status'))
    const leave = createEvent.dragLeave(shell, { dataTransfer })
    Object.defineProperty(leave, 'relatedTarget', { value: document.body })
    fireEvent(shell, leave)
    expect(screen.getByRole('status')).toBeInTheDocument()
    fireEvent.drop(document.body, { dataTransfer })
    await waitFor(() => expect(screen.queryByText('Drop to attach')).not.toBeInTheDocument())
    expect(await screen.findByRole('img', { name: 'receipt.png' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(props.handleSend).toHaveBeenCalledWith(
      expect.objectContaining({
        images: [
          expect.objectContaining({
            name: 'receipt.png',
            previewUrl: expect.stringContaining('data:image/png;base64,'),
          }),
        ],
      })
    )
  })

  it('ignores text drags and clears the drop overlay only when leaving the window or cancelling', async () => {
    renderChatInput()
    const shell = screen
      .getByRole('button', { name: 'Add files or mentions' })
      .closest('[data-chat-input-mode]') as HTMLElement
    fireEvent.dragEnter(document.body, { dataTransfer: { types: ['text/plain'], items: [] } })
    await waitFor(() => expect(screen.queryByText('Drop to attach')).not.toBeInTheDocument())
    fireEvent.dragEnter(document.body, { dataTransfer: { types: ['Files'], items: [] } })
    expect(screen.getByText('Drop to attach')).toBeInTheDocument()
    const leaveComposer = createEvent.dragLeave(shell)
    Object.defineProperty(leaveComposer, 'relatedTarget', { value: document.body })
    fireEvent(shell, leaveComposer)
    expect(screen.getByText('Drop to attach')).toBeInTheDocument()
    fireEvent.dragLeave(document.body)
    await waitFor(() => expect(screen.queryByText('Drop to attach')).not.toBeInTheDocument())
    fireEvent.dragEnter(document.body, { dataTransfer: { types: ['Files'], items: [] } })
    fireEvent.dragEnd(window)
    await waitFor(() => expect(screen.queryByText('Drop to attach')).not.toBeInTheDocument())
  })

  it('previews an unsent attachment without sending or removing it, and keeps remove separate', async () => {
    const props = renderChatInput({ input: 'Keep my draft' })
    const user = userEvent.setup()
    const file = new File(['image'], 'preview.png', { type: 'image/png' })
    fireEvent.drop(document.body, {
      dataTransfer: { types: ['Files'], files: [file], items: [] },
    })
    const trigger = await screen.findByRole('button', { name: 'Preview preview.png' })
    await user.click(trigger)
    const dialog = await screen.findByRole('dialog', { name: 'Image preview' })
    expect(within(dialog).getByRole('img', { name: 'preview.png' })).toHaveAttribute(
      'src',
      expect.stringContaining('data:image/png;base64,')
    )
    await user.click(within(dialog).getByRole('button', { name: 'Close image preview' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Image preview' })).not.toBeInTheDocument()
    )
    expect(screen.getByRole('textbox')).toHaveTextContent('Keep my draft')
    expect(props.handleSend).not.toHaveBeenCalled()
    trigger.focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('dialog', { name: 'Image preview' })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Image preview' })).not.toBeInTheDocument()
    )
    await user.click(screen.getByRole('button', { name: 'Remove preview.png' }))
    expect(screen.queryByRole('button', { name: 'Preview preview.png' })).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'Image preview' })).not.toBeInTheDocument()
  })

  it('stages and sends a PDF as a file attachment without a MIME label', async () => {
    const props = renderChatInput({ input: '' })
    const file = new File(['%PDF-1.7 sample'], 'statement.pdf', { type: 'application/pdf' })
    fireEvent.drop(document.body, {
      dataTransfer: { types: ['Files'], files: [file], items: [] },
    })
    expect(await screen.findByText('statement.pdf')).toBeInTheDocument()
    expect(screen.queryByText('application/pdf')).not.toBeInTheDocument()
    expect(uploadChatAttachmentMock).toHaveBeenCalledWith('session-chat-input', file)
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(props.handleSend).toHaveBeenCalledWith(
      expect.objectContaining({
        files: [expect.objectContaining({ name: 'statement.pdf', mediaType: 'application/pdf' })],
      })
    )
  })

  it('does not apply a completed removal to a replacement draft', async () => {
    const queryClient = new QueryClient()
    const props: InputProps = {
      sessionId: 'attachment-race-thread',
      input: '',
      mentions: [],
      setInput: vi.fn(),
      setMentions: vi.fn(),
      isProcessing: false,
      handleSend: vi.fn(),
      model: 'reasoning',
      onModelChange: vi.fn(),
      draftKey: 'draft-1',
    }
    const content = (draftKey: string) => (
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput {...props} draftKey={draftKey} />
        </QueryClientProvider>
      </MemoryRouter>
    )
    const view = render(content('draft-1'))
    fireEvent.drop(document.body, {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['pdf'], 'shared.pdf', { type: 'application/pdf' })],
        items: [],
      },
    })
    expect(await screen.findByText('shared.pdf')).toBeInTheDocument()
    let release!: () => void
    discardChatAttachmentMock.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          release = resolve
        })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Remove shared.pdf' }))
    view.rerender(content('draft-2'))
    await act(async () => {
      release()
    })
    expect(screen.getByText('shared.pdf')).toBeInTheDocument()
  })

  it('discards a late upload after the composer draft has changed', async () => {
    const queryClient = new QueryClient()
    const props: InputProps = {
      sessionId: 'upload-race-thread',
      input: '',
      mentions: [],
      setInput: vi.fn(),
      setMentions: vi.fn(),
      isProcessing: false,
      handleSend: vi.fn(),
      model: 'reasoning',
      onModelChange: vi.fn(),
    }
    const content = (draftKey: string) => (
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput {...props} draftKey={draftKey} />
        </QueryClientProvider>
      </MemoryRouter>
    )
    const uploaded = {
      id: 'late-upload',
      name: 'late.pdf',
      mediaType: 'application/pdf',
      byteLength: 3,
      sourceId: 'attachment:late-upload',
      relativePath: 'late.pdf',
      sha256: 'a'.repeat(64),
      contentHref: '/attachments/late-upload',
    }
    let release!: (value: typeof uploaded) => void
    uploadChatAttachmentMock.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = resolve
        })
    )
    const view = render(content('draft-1'))
    fireEvent.drop(document.body, {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['pdf'], 'late.pdf', { type: 'application/pdf' })],
        items: [],
      },
    })
    view.rerender(content('draft-2'))
    await act(async () => {
      release(uploaded)
    })
    expect(screen.queryByText('late.pdf')).not.toBeInTheDocument()
    expect(discardChatAttachmentsMock).toHaveBeenCalledWith('upload-race-thread', [uploaded])
  })

  it('places the caret at the end when external text is applied', async () => {
    const queryClient = new QueryClient()
    const baseProps: React.ComponentProps<typeof ChatInput> = {
      input: '',
      setInput: vi.fn(),
      mentions: [],
      setMentions: vi.fn(),
      isProcessing: false,
      handleSend: vi.fn(),
      model: 'reasoning',
      onModelChange: vi.fn(),
    }
    const appliedText = 'Review my subscriptions and identify the easiest savings.'
    const view = render(
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput {...baseProps} />
        </QueryClientProvider>
      </MemoryRouter>
    )
    const textbox = screen
      .getByText('Ask a follow-up')
      .parentElement?.querySelector('[contenteditable]') as HTMLElement

    textbox.focus()
    view.rerender(
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput {...baseProps} input={appliedText} />
        </QueryClientProvider>
      </MemoryRouter>
    )

    await waitFor(() => expect(textbox).toHaveTextContent(appliedText))
    await waitFor(() => {
      const selection = window.getSelection()
      const anchorNode = selection?.anchorNode
      expect(anchorNode).not.toBeNull()
      if (!selection || !anchorNode) throw new Error('Expected an active composer selection')
      const caretRange = document.createRange()
      caretRange.selectNodeContents(textbox)
      caretRange.setEnd(anchorNode, selection.anchorOffset)
      expect(caretRange.toString().length).toBe(appliedText.length)
    })
  })

  it('sends with plain Enter and keeps Shift+Enter for newline input', () => {
    const props = renderChatInput()
    const textbox = screen
      .getByText('Ask a follow-up')
      .parentElement?.querySelector('[contenteditable]')
    expect(textbox).toBeTruthy()

    fireEvent.keyDown(textbox as Element, { key: 'Enter' })
    expect(props.handleSend).toHaveBeenCalledTimes(1)

    fireEvent.keyDown(textbox as Element, { key: 'Enter', shiftKey: true })
    expect(props.handleSend).toHaveBeenCalledTimes(1)
  })

  it('does not send while an IME composition is confirming text', () => {
    const props = renderChatInput()
    const textbox = screen
      .getByText('Ask a follow-up')
      .parentElement?.querySelector('[contenteditable]')
    expect(textbox).toBeTruthy()

    fireEvent.keyDown(textbox as Element, { key: 'Enter', isComposing: true })
    fireEvent.keyDown(textbox as Element, { key: 'Enter', keyCode: 229 })
    expect(props.handleSend).not.toHaveBeenCalled()
  })

  it('keeps slash-prefixed input as ordinary text without command UI or interception', async () => {
    const props = renderChatInput({ input: '/model' })
    const editor = screen.getByRole('textbox')
    await waitFor(() => expect(editor).toHaveTextContent('/model'))
    await act(async () => {
      editor.focus()
      const node = editor.querySelector('[data-lexical-text]')?.firstChild
      if (!node) throw new Error('Expected draft text')
      const range = document.createRange()
      range.setStart(node, 6)
      range.collapse(true)
      window.getSelection()?.removeAllRanges()
      window.getSelection()?.addRange(range)
      fireEvent(document, new Event('selectionchange'))
    })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '移除指令' })).not.toBeInTheDocument()
    fireEvent.keyDown(editor, { key: 'Enter', isComposing: true })
    expect(props.handleSend).not.toHaveBeenCalled()
    fireEvent.keyDown(editor, { key: 'Enter' })
    expect(props.handleSend).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ query: '/model' })
    )
  })

  it('handles account mention keys before the send-on-enter command', () => {
    expect(CHAT_MENTION_KEY_COMMAND_PRIORITY).toBe(COMMAND_PRIORITY_CRITICAL)
  })

  it('queues active-turn input without conflating it with Stop', () => {
    const onStopGeneration = vi.fn()
    const props = renderChatInput({
      input: 'next question',
      isProcessing: true,
      onStopGeneration,
    })
    const textbox = screen
      .getByText('Ask a follow-up')
      .parentElement?.querySelector('[contenteditable]')
    expect(textbox).toHaveAttribute('contenteditable', 'true')
    expect(screen.queryByLabelText('Stop generation')).toBeNull()
    fireEvent.click(screen.getByLabelText('Steer active turn'))
    expect(props.handleSend).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('Stop generation')).toBeInTheDocument()
    expect(onStopGeneration).not.toHaveBeenCalled()
  })

  it.each(['Enter', 'Tab'])('sends an active follow-up with %s', key => {
    const props = renderChatInput({ input: 'change direction', isProcessing: true, onStopGeneration: vi.fn() })
    fireEvent.keyDown(screen.getByRole('textbox'), { key })
    expect(props.handleSend).toHaveBeenCalledTimes(1)
    expect(vi.mocked(props.handleSend).mock.lastCall?.[0]?.queue).toBe(key === 'Tab' ? true : undefined)
  })

  it('renders multiple queued inputs with exact per-item actions', async () => {
    const user = userEvent.setup()
    const onSteerQueuedTurn = vi.fn()
    const onDeleteQueuedTurn = vi.fn()
    const onEditQueuedTurn = vi.fn()
    const onOpenQueuedTurnInSideChat = vi.fn()
    renderChatInput({
      input: '',
      isProcessing: true,
      onStopGeneration: vi.fn(),
      turnQueue: {
        activeTurnId: 'turn-1',
        startPending: false,
        pendingSteers: 0,
        queuedMessages: 2,
        interruptPending: false,
        pausedReason: null,
        supported: true,
        unsupportedReason: null,
        items: [
          {
            delivery: 'queued',
            pausedReason: null,
            submission: {
              clientUserMessageId: 'queued-1',
              query: 'UI details',
              mentions: [],
              model: 'grok-4.3-latest',
              effort: 'high',
            },
          },
          {
            delivery: 'queued',
            pausedReason: null,
            submission: {
              clientUserMessageId: 'queued-2',
              query: 'Multiple queue support',
              mentions: [],
              model: 'grok-4.3-latest',
              effort: 'high',
            },
          },
        ],
      },
      onSteerQueuedTurn,
      onDeleteQueuedTurn,
      onEditQueuedTurn,
      onOpenQueuedTurnInSideChat,
    })

    expect(screen.getAllByTestId('queued-chat-input')).toHaveLength(2)
    expect(screen.getByLabelText('Queued chat inputs')).toHaveClass('vestry-chat-composer-surface')
    expect(document.querySelector('[data-chat-input-mode="default"]')).toHaveClass(
      'vestry-chat-composer-surface'
    )
    const dragHandles = document.querySelectorAll('[data-queue-drag-handle-icon]')
    expect(dragHandles).toHaveLength(2)
    for (const handle of dragHandles) {
      expect(handle).toHaveClass('opacity-0', 'group-hover/queued-message:opacity-100')
    }
    expect(document.querySelectorAll('[data-codex-queued-message-icon]')).toHaveLength(2)
    fireEvent.click(screen.getByRole('button', { name: 'Steer “Multiple queue support”' }))
    expect(onSteerQueuedTurn).toHaveBeenCalledWith('queued-2')
    fireEvent.click(screen.getByRole('button', { name: 'Delete “UI details”' }))
    expect(onDeleteQueuedTurn).toHaveBeenCalledWith('queued-1')

    await user.click(screen.getByRole('button', { name: 'More options for “UI details”' }))
    await user.click(await screen.findByRole('button', { name: 'Edit message' }))
    expect(onEditQueuedTurn).toHaveBeenCalledWith('queued-1')

    await user.click(
      screen.getByRole('button', { name: 'More options for “Multiple queue support”' })
    )
    await user.click(await screen.findByRole('button', { name: 'Open in side chat' }))
    expect(onOpenQueuedTurnInSideChat).toHaveBeenCalledWith('queued-2')
  })

  it('restores a failed send through the original retry action', () => {
    const onRetryQueuedTurn = vi.fn()
    renderChatInput({
      input: '',
      isProcessing: false,
      turnQueue: {
        activeTurnId: null,
        startPending: false,
        pendingSteers: 0,
        queuedMessages: 1,
        interruptPending: false,
        pausedReason: 'sendFailed',
        supported: true,
        unsupportedReason: null,
        items: [
          {
            delivery: 'queued',
            pausedReason: 'sendFailed',
            submission: {
              clientUserMessageId: 'failed-1',
              query: 'Keep this exact message',
              mentions: [],
              model: 'grok-4.3-latest',
              effort: 'high',
            },
          },
        ],
      },
      onRetryQueuedTurn,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Retry “Keep this exact message”' }))
    expect(onRetryQueuedTurn).toHaveBeenCalledWith('failed-1')
    expect(screen.queryByText(/cancelled/i)).toBeNull()
    expect(document.querySelector('[data-codex-queued-message-icon]')).toBeInTheDocument()
    expect(document.querySelector('[data-queue-drag-handle-icon]')).toBeNull()
    expect(screen.queryByRole('button', { name: /Reorder/ })).toBeNull()
  })

  it('shows only stop while streaming when composer is empty', () => {
    const onStopGeneration = vi.fn()
    renderChatInput({
      input: '   ',
      isProcessing: true,
      onStopGeneration,
    })
    expect(screen.getByLabelText('Stop generation')).toBeTruthy()
    expect(screen.queryByLabelText('Steer active turn')).toBeNull()
    expect(screen.queryByLabelText('Send message')).toBeNull()
    fireEvent.click(screen.getByLabelText('Stop generation'))
    expect(onStopGeneration).toHaveBeenCalledTimes(1)
  })

  it('keeps standard composer controls available with an empty placeholder', () => {
    renderChatInput({ composerPlaceholder: '' })

    expect(screen.getByRole('button', { name: 'Send message' })).toBeVisible()
    expect(screen.queryByText('Ask a follow-up')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Select model' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Add files or mentions' })).toBeVisible()
    expect(screen.getByRole('textbox')).toBeVisible()
    expect(document.querySelector('[data-chat-input-mode="default"]')).toBeInTheDocument()
  })

  it('does not expose a web search toggle (search is always on)', () => {
    renderChatInput()
    expect(screen.queryByRole('button', { name: 'Enable web search' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Disable web search' })).not.toBeInTheDocument()
  })

  it('opens the existing mention picker from the plus button without a CSV input', async () => {
    const onMissionArmedChange = vi.fn()
    const props = renderChatInput({ input: '', onMissionArmedChange })

    expect(screen.queryByRole('button', { name: 'Clear Mission' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))

    expect(await screen.findByRole('listbox', { name: 'Mention' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Add' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /Files and folders/ })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /Mission/ })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Plugins' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Select a CSV file')).toBeNull()
    expect(document.querySelector('input[type="file"]')).toBeNull()

    fireEvent.click(
      within(screen.getByRole('region', { name: 'Plugins' })).getAllByRole('option')[0]
    )
    await waitFor(() =>
      expect(props.setMentions).toHaveBeenCalledWith([expect.objectContaining({ type: 'plugin' })])
    )
  })

  it('enables Mission from Add and renders only the removable Codex-style footer indicator', async () => {
    const onMissionArmedChange = vi.fn()
    const queryClient = new QueryClient()
    const baseProps: React.ComponentProps<typeof ChatInput> = {
      input: '',
      setInput: vi.fn(),
      mentions: [],
      setMentions: vi.fn(),
      isProcessing: false,
      handleSend: vi.fn(),
      model: 'reasoning',
      onModelChange: vi.fn(),
      onMissionArmedChange,
    }
    const view = render(
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput {...baseProps} />
        </QueryClientProvider>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    fireEvent.click(await screen.findByRole('option', { name: /Mission/ }))
    expect(onMissionArmedChange).toHaveBeenCalledWith(true)

    view.rerender(
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput {...baseProps} missionArmed />
        </QueryClientProvider>
      </MemoryRouter>
    )

    const clearMission = screen.getByRole('button', { name: 'Clear Mission' })
    expect(clearMission).toHaveTextContent('Mission')
    expect(clearMission).toHaveClass('h-7', 'rounded-full', 'px-2', 'text-[14px]')
    expect(clearMission.previousElementSibling).toHaveClass('h-4', 'w-px')
    fireEvent.click(clearMission)
    expect(onMissionArmedChange).toHaveBeenLastCalledWith(false)
  })

  it('uploads an image from the file picker and sends an image-only turn', async () => {
    const handleSend = vi.fn()
    const onModelChange = vi.fn()
    const image = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'statement.png', {
      type: 'image/png',
    })
    const uploaded = {
      id: 'server-image',
      name: image.name,
      mediaType: 'image/png',
      sourceId: 'attachment:server-image',
      relativePath: 'attachments/server-image-statement.png',
      sha256: 'a'.repeat(64),
      byteLength: 8,
      contentHref: '/agents/sessions/thread-1/attachments/server-image/content',
    }
    uploadChatAttachmentMock.mockResolvedValueOnce(uploaded)
    let picker: HTMLInputElement | null = null
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(function () {
      picker = this
    })
    renderChatInput({
      sessionId: 'thread-1',
      input: '',
      handleSend,
      onModelChange,
      model: 'deepseek-flash-effort-high',
    })

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    fireEvent.click(await screen.findByRole('option', { name: /Files and folders/ }))
    expect(picker).not.toBeNull()
    fireEvent.change(picker as HTMLInputElement, { target: { files: [image] } })

    expect(await screen.findByRole('img', { name: 'statement.png' })).toBeInTheDocument()
    expect(uploadChatAttachmentMock).toHaveBeenCalledWith('thread-1', expect.any(File))
    expect(onModelChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(handleSend).toHaveBeenCalledWith({
      query: '',
      mentions: [],
      files: [],
      images: [
        {
          ...uploaded,
          previewUrl: expect.stringMatching(/^data:image\/png;base64,/),
          detail: 'high',
        },
      ],
    })
    clickSpy.mockRestore()
  })

  it('uploads more than four images without changing the selected model', async () => {
    const props = renderChatInput({ input: '', model: 'deepseek-flash-effort-high' })
    const files = Array.from(
      { length: 5 },
      (_, index) => new File(['image'], `card-${index}.png`, { type: 'image/png' })
    )
    fireEvent.drop(document.body, {
      dataTransfer: { types: ['Files'], files, items: [] },
    })
    for (const file of files) {
      expect(await screen.findByRole('img', { name: file.name })).toBeInTheDocument()
    }
    expect(props.onModelChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(props.handleSend).toHaveBeenCalledWith(
      expect.objectContaining({ images: expect.any(Array) })
    )
    expect(vi.mocked(props.handleSend).mock.calls[0][0].images).toHaveLength(5)
  })

  it('uploads an ordinary file into the Chat workspace before sending its reference', async () => {
    const handleSend = vi.fn()
    const file = new File(['date,amount'], 'statement.csv', { type: 'text/csv' })
    const uploaded = {
      id: 'server-file',
      name: file.name,
      mediaType: file.type,
      sourceId: 'attachment:server-file',
      relativePath: 'attachments/server-file-statement.csv',
      sha256: 'a'.repeat(64),
      byteLength: file.size,
      contentHref: '/agents/sessions/thread-1/attachments/server-file/content',
    }
    uploadChatAttachmentMock.mockResolvedValueOnce(uploaded)
    let picker: HTMLInputElement | null = null
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(function () {
      picker = this
    })
    renderChatInput({ sessionId: 'thread-1', input: '', handleSend })

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    fireEvent.click(await screen.findByRole('option', { name: /Files and folders/ }))
    expect(picker).not.toBeNull()
    fireEvent.change(picker as HTMLInputElement, { target: { files: [file] } })

    expect(await screen.findByText('statement.csv')).toBeInTheDocument()
    expect(uploadChatAttachmentMock).toHaveBeenCalledWith('thread-1', expect.any(File))
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(handleSend).toHaveBeenCalledWith({
      query: '',
      mentions: [],
      images: [],
      files: [uploaded],
    })
    clickSpy.mockRestore()
  })

  it('rolls back a partially uploaded attachment batch', async () => {
    const first = new File(['a'], 'first.csv', { type: 'text/csv' })
    const second = new File(['b'], 'second.csv', { type: 'text/csv' })
    const uploaded = {
      id: 'first',
      name: first.name,
      mediaType: first.type,
      sourceId: 'attachment:first',
      relativePath: 'attachments/first.csv',
      sha256: 'a'.repeat(64),
      byteLength: first.size,
      contentHref: '/agents/sessions/thread-1/attachments/first/content',
    }
    uploadChatAttachmentMock.mockResolvedValueOnce(uploaded).mockRejectedValueOnce(new Error('bad'))
    let picker: HTMLInputElement | null = null
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(function () {
      picker = this
    })
    renderChatInput({ sessionId: 'thread-1', input: '', handleSend: vi.fn() })

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    fireEvent.click(await screen.findByRole('option', { name: /Files and folders/ }))
    fireEvent.change(picker as HTMLInputElement, { target: { files: [first, second] } })

    expect(discardChatAttachmentsMock).not.toHaveBeenCalled()
    expect(screen.queryByText('first.csv')).not.toBeInTheDocument()
    clickSpy.mockRestore()
  })

  it('discards an uploaded image when local preview decoding fails', async () => {
    const image = new File(['not-an-image'], 'broken.png', { type: 'image/png' })
    const uploaded = {
      id: 'broken-image',
      name: image.name,
      mediaType: image.type,
      sourceId: 'attachment:broken-image',
      relativePath: 'attachments/broken-image.png',
      sha256: 'a'.repeat(64),
      byteLength: image.size,
      contentHref: '/agents/sessions/thread-1/attachments/broken-image/content',
    }
    uploadChatAttachmentMock.mockResolvedValueOnce(uploaded)
    const readSpy = vi.spyOn(FileReader.prototype, 'readAsDataURL').mockImplementation(function () {
      this.onerror?.(new ProgressEvent('error'))
    })
    let picker: HTMLInputElement | null = null
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(function () {
      picker = this
    })
    renderChatInput({ sessionId: 'thread-1', input: '', handleSend: vi.fn() })

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    fireEvent.click(await screen.findByRole('option', { name: /Files and folders/ }))
    fireEvent.change(picker as HTMLInputElement, { target: { files: [image] } })

    await waitFor(() =>
      expect(discardChatAttachmentMock).toHaveBeenCalledWith('thread-1', uploaded.id)
    )
    expect(screen.queryByRole('img', { name: image.name })).not.toBeInTheDocument()
    readSpy.mockRestore()
    clickSpy.mockRestore()
  })

  it('does not discard controller-owned draft attachments when its view unmounts', async () => {
    const file = new File(['date,amount'], 'draft.csv', { type: 'text/csv' })
    const uploaded = {
      id: 'draft-file',
      name: file.name,
      mediaType: file.type,
      sourceId: 'attachment:draft-file',
      relativePath: 'attachments/draft-file.csv',
      sha256: 'a'.repeat(64),
      byteLength: file.size,
      contentHref: '/agents/sessions/thread-1/attachments/draft-file/content',
    }
    uploadChatAttachmentMock.mockResolvedValueOnce(uploaded)
    let picker: HTMLInputElement | null = null
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(function () {
      picker = this
    })
    const queryClient = new QueryClient()
    const view = render(
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>
          <ChatInput
            sessionId="thread-1"
            input=""
            setInput={vi.fn()}
            mentions={[]}
            isProcessing={false}
            handleSend={vi.fn()}
            model="reasoning"
            onModelChange={vi.fn()}
          />
        </QueryClientProvider>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add files or mentions' }))
    fireEvent.click(await screen.findByRole('option', { name: /Files and folders/ }))
    fireEvent.change(picker as HTMLInputElement, { target: { files: [file] } })
    expect(await screen.findByText(file.name)).toBeInTheDocument()
    view.unmount()

    expect(discardChatAttachmentsMock).not.toHaveBeenCalled()
    clickSpy.mockRestore()
  })
})
