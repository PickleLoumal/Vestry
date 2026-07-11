import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { COMMAND_PRIORITY_CRITICAL } from 'lexical'
import { describe, expect, it, vi } from 'vitest'

import { ChatInput } from '../ChatInput'
import { ACCOUNT_MENTION_KEY_COMMAND_PRIORITY } from '../mentions/AccountMentionPlugin'

vi.mock('@/shared/api', () => ({
  useListAccountsAccountsGet: () => ({ data: { data: [] } }),
}))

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

  it('keeps the composer available while hiding model and web controls in focus mode', () => {
    renderChatInput({ focusMode: true })

    expect(screen.getByLabelText('Send message')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Select model' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Enable web search' })).not.toBeInTheDocument()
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
