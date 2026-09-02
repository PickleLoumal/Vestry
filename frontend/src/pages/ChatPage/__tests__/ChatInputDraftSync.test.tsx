import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { ChatInput } from '../ChatInput'

vi.mock('@/shared/api', () => ({
  useListAccountsAccountsGet: () => ({ data: { data: [] } }),
}))

vi.mock('../mentions/ChatComposer', () => ({
  ChatComposer: ({
    input,
    onPayloadChange,
    onSend,
  }: {
    input: string
    onPayloadChange: (payload: { query: string; mentions: [] }) => void
    onSend: () => void
  }) => (
    <div>
      <span data-testid="composer-value">{input}</span>
      <button type="button" onClick={() => onPayloadChange({ query: 'x', mentions: [] })}>
        Type locally
      </button>
      <button type="button" onClick={onSend}>
        Submit locally
      </button>
    </div>
  ),
}))

describe('ChatInput draft synchronization', () => {
  it('synchronizes the page draft immediately and keeps it clear after send', async () => {
    const handleSend = vi.fn()
    const queryClient = new QueryClient()

    function Harness() {
      const [input, setInput] = useState('')
      return (
        <>
          <span data-testid="page-draft">{input}</span>
          <ChatInput
            input={input}
            setInput={setInput}
            mentions={[]}
            setMentions={vi.fn()}
            isProcessing={false}
            handleSend={handleSend}
            model="reasoning"
            onModelChange={vi.fn()}
          />
        </>
      )
    }

    render(
      <QueryClientProvider client={queryClient}>
        <Harness />
      </QueryClientProvider>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Type locally' }))
    expect(screen.getByTestId('composer-value')).toHaveTextContent('x')
    expect(screen.getByTestId('page-draft')).toHaveTextContent('x')
    fireEvent.click(screen.getByRole('button', { name: 'Submit locally' }))

    expect(handleSend).toHaveBeenCalledWith({ query: 'x', mentions: [], images: [] })
    await waitFor(() => expect(screen.getByTestId('composer-value')).toHaveTextContent(''))
    expect(screen.getByTestId('page-draft')).toHaveTextContent('')
  })
})
