import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ChatInput } from '../ChatInput'

function renderChatInput(overrides: Partial<React.ComponentProps<typeof ChatInput>> = {}) {
  const props: React.ComponentProps<typeof ChatInput> = {
    input: 'hello',
    setInput: vi.fn(),
    isProcessing: false,
    handleSend: vi.fn(),
    model: 'reasoning',
    onModelChange: vi.fn(),
    ...overrides,
  }

  render(<ChatInput {...props} />)
  return props
}

describe('ChatInput', () => {
  it('sends only with Cmd/Ctrl+Enter, leaving plain Enter for newline input', () => {
    const props = renderChatInput()
    const textbox = screen.getByPlaceholderText('Ask anything...')

    fireEvent.keyDown(textbox, { key: 'Enter' })
    expect(props.handleSend).not.toHaveBeenCalled()

    fireEvent.keyDown(textbox, { key: 'Enter', metaKey: true })
    expect(props.handleSend).toHaveBeenCalledTimes(1)

    fireEvent.keyDown(textbox, { key: 'Enter', ctrlKey: true })
    expect(props.handleSend).toHaveBeenCalledTimes(2)
  })
})
