import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'

import { ChatInput } from '../ChatInput'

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
  it('sends only with Cmd/Ctrl+Enter, leaving plain Enter for newline input', () => {
    const props = renderChatInput()
    const textbox = screen.getByText('Ask a follow-up').parentElement?.querySelector('[contenteditable]')
    expect(textbox).toBeTruthy()

    fireEvent.keyDown(textbox as Element, { key: 'Enter' })
    expect(props.handleSend).not.toHaveBeenCalled()

    fireEvent.keyDown(textbox as Element, { key: 'Enter', metaKey: true })
    expect(props.handleSend).toHaveBeenCalledTimes(1)

    fireEvent.keyDown(textbox as Element, { key: 'Enter', ctrlKey: true })
    expect(props.handleSend).toHaveBeenCalledTimes(2)
  })

  it('shows only send while streaming when composer has text (no separate stop button)', () => {
    const onStopGeneration = vi.fn()
    const props = renderChatInput({
      input: 'next question',
      isProcessing: true,
      onStopGeneration,
    })
    const textbox = screen.getByText('Ask a follow-up').parentElement?.querySelector('[contenteditable]')
    expect(textbox).toHaveAttribute('contenteditable', 'true')
    expect(screen.queryByLabelText('Stop generation')).toBeNull()
    fireEvent.keyDown(textbox as Element, { key: 'Enter', metaKey: true })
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
})

