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
})
