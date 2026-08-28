import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { COMMAND_PRIORITY_CRITICAL } from 'lexical'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

import { ChatInput } from '../ChatInput'
import { ACCOUNT_MENTION_KEY_COMMAND_PRIORITY } from '../mentions/AccountMentionPlugin'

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
    <QueryClientProvider client={queryClient}>
      <ChatInput {...props} />
    </QueryClientProvider>
  )
  return props
}

describe('ChatInput', () => {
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
      <QueryClientProvider client={queryClient}>
        <ChatInput {...baseProps} />
      </QueryClientProvider>
    )
    const textbox = screen
      .getByText('Ask a follow-up')
      .parentElement?.querySelector('[contenteditable]') as HTMLElement

    textbox.focus()
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <ChatInput {...baseProps} input={appliedText} />
      </QueryClientProvider>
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

  it('handles account mention keys before the send-on-enter command', () => {
    expect(ACCOUNT_MENTION_KEY_COMMAND_PRIORITY).toBe(COMMAND_PRIORITY_CRITICAL)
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
    fireEvent.click(screen.getByLabelText('Queue message'))
    expect(props.handleSend).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('Stop generation')).toBeInTheDocument()
    expect(onStopGeneration).not.toHaveBeenCalled()
  })

  it('renders multiple queued inputs with exact per-item actions', async () => {
    const user = userEvent.setup()
    const onSteerQueuedTurn = vi.fn()
    const onDeleteQueuedTurn = vi.fn()
    const onEditQueuedTurn = vi.fn()
    const onOpenQueuedTurnInSideChat = vi.fn()
    const onQueueingPreferenceChange = vi.fn()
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
        queueingPreference: 'queue',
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
      onQueueingPreferenceChange,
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

  it('renders interrupted Resume and failed Retry without cancelled copy', () => {
    const onResumeQueuedTurns = vi.fn()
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
        queueingPreference: 'queue',
        pausedReason: 'interrupted',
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
      onResumeQueuedTurns,
      onRetryQueuedTurn,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    expect(onResumeQueuedTurns).toHaveBeenCalledTimes(1)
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

  it('keeps the composer available while hiding model controls in focus mode', () => {
    renderChatInput({ focusMode: true, composerPlaceholder: '' })

    expect(screen.getByLabelText('Send message')).toBeInTheDocument()
    expect(screen.queryByText('Ask a follow-up')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Select model' })).not.toBeInTheDocument()
    expect(document.querySelector('[data-chat-input-mode="focus"]')).toHaveClass(
      'min-h-11',
      'flex-row',
      'rounded-full'
    )
    expect(document.querySelector('[contenteditable]')).toHaveClass('min-h-7', 'max-h-[120px]')
  })

  it('does not expose a web search toggle (search is always on)', () => {
    renderChatInput()
    expect(screen.queryByRole('button', { name: 'Enable web search' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Disable web search' })).not.toBeInTheDocument()
  })

  it('passes a selected CSV file to the conversational import flow', () => {
    const onAddFiles = vi.fn()
    renderChatInput({ onAddFiles })
    const file = new File(['Date,Amount\n2026-07-01,-42'], 'statement.csv', {
      type: 'text/csv',
    })

    fireEvent.click(screen.getByRole('button', { name: 'Add files' }))
    fireEvent.change(screen.getByLabelText('Select a CSV file'), {
      target: { files: [file] },
    })

    expect(onAddFiles).toHaveBeenCalledOnce()
    expect(onAddFiles.mock.calls[0][0][0]).toBe(file)
  })
})
