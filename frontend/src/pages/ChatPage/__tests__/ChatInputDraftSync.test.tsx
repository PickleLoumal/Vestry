import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ChatInput } from '../ChatInput'
import { CHAT_MODEL_PREFERENCES_KEY, useChatModelPreferences } from '../useChatModelPreferences'

beforeEach(() => window.localStorage.clear())

vi.mock('@/shared/api/generated/endpoints/provider-credentials/provider-credentials', () => ({
  useGetProviderCredentialStatusProviderCredentialsGet: () => ({
    data: { configured: { deepseek: true, openai: true, chatgpt: true } },
    isStale: false,
  }),
}))
vi.mock('@/components/settings/useChatGPTConnection', () => ({
  CHATGPT_USAGE_URL: 'https://chatgpt.com/settings/usage',
  useChatGPTModels: () => ({ data: { models: [{ id: 'gpt-6.1-terra' }] }, isStale: false }),
  chatGPTErrorMessage: () => 'Connection unavailable',
}))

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
  it('shows the complete model catalog with a saved DeepSeek-only legacy preference', () => {
    window.localStorage.setItem(
      `${CHAT_MODEL_PREFERENCES_KEY}:user-a`,
      JSON.stringify({
        defaultModeId: 'deepseek-flash-effort-high',
        enabledModelKeys: ['deepseek-flash', 'deepseek-v4-pro'],
      })
    )
    const onModelChange = vi.fn()
    function Harness() {
      const { preferences } = useChatModelPreferences('user-a')
      return (
        <ChatInput
          images={[]}
          setImages={vi.fn()}
          files={[]}
          setFiles={vi.fn()}
          input=""
          setInput={vi.fn()}
          mentions={[]}
          setMentions={vi.fn()}
          isProcessing={false}
          handleSend={vi.fn()}
          model={preferences.defaultModeId}
          onModelChange={onModelChange}
        />
      )
    }
    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <Harness />
        </QueryClientProvider>
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Select model' }))
    fireEvent.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
    for (const name of ['GPT-6.1 Sol', 'GPT-6.1 Terra']) {
      expect(screen.getAllByRole('button', { name, exact: true })).toHaveLength(1)
    }
    fireEvent.click(screen.getByRole('button', { name: 'GPT-6.1 Terra', exact: true }))
    expect(onModelChange).toHaveBeenCalledWith('chatgpt:gpt-6.1-terra:effort:high')
    expect(screen.queryByText('Manage AI connections in Settings')).not.toBeInTheDocument()
  })

  it('synchronizes the page draft immediately and keeps it clear after send', async () => {
    const handleSend = vi.fn()
    const queryClient = new QueryClient()

    function Harness() {
      const [input, setInput] = useState('')
      return (
        <>
          <span data-testid="page-draft">{input}</span>
          <ChatInput
            images={[]}
            setImages={vi.fn()}
            files={[]}
            setFiles={vi.fn()}
            input={input}
            setInput={setInput}
            mentions={[]}
            setMentions={vi.fn()}
            isProcessing={false}
            handleSend={(payload) => {
              handleSend(payload)
              setInput('')
            }}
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

    expect(handleSend).toHaveBeenCalledWith({ query: 'x', mentions: [], images: [], files: [] })
    await waitFor(() => expect(screen.getByTestId('composer-value')).toHaveTextContent(''))
    expect(screen.getByTestId('page-draft')).toHaveTextContent('')
  })
})
