import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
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

  it('shows only send while streaming when composer has text (no separate stop button)', () => {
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
    fireEvent.keyDown(textbox as Element, { key: 'Enter' })
    expect(props.handleSend).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByLabelText('Send message (stops current reply)'))
    expect(props.handleSend).toHaveBeenCalledTimes(2)
    expect(onStopGeneration).not.toHaveBeenCalled()
  })

  it('shows only stop while streaming when composer is empty', () => {
    const onStopGeneration = vi.fn()
    renderChatInput({
      input: '   ',
      isProcessing: true,
      onStopGeneration,
    })
    expect(screen.getByLabelText('Stop generation')).toBeTruthy()
    expect(screen.queryByLabelText('Send message (stops current reply)')).toBeNull()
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
